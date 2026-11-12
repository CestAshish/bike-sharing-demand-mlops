"""Retrain, evaluate and promote the bike demand model.

Each public function is one task of the ``bike_model_training`` DAG and takes
and returns a JSON-serialisable payload (Airflow XCom). The database is
accessed with SQLAlchemy Core only: Airflow's image ships SQLAlchemy 1.4, so
the API's 2.0 ORM models must not be imported here.

Data contract (see ``scripts/prepare_training_data.py``):
- ``data/training/base.csv``  first training set (Jan 2011 to mid-Feb 2012)
- ``data/training/test.csv``  frozen evaluation set (Aug to Dec 2012); the
  candidate and the champion are always scored on these same rows
- ``data/good_data``          validated labelled rows not trained on yet
- ``data/archived_data/vN``   rows already used by promoted version N
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import statistics as stats
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import mlflow
import mlflow.sklearn
import numpy as np
import pandas as pd
import requests
from mlflow.models import infer_signature
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sqlalchemy import MetaData, Table, insert, select, text, update

from app.database.session import engine
from app.model_registry import (
    CHAMPION_ALIAS,
    MODEL_NAME,
    configure_tracking,
    get_champion_version,
)
from app.notifications.teams import build_adaptive_card, post_to_teams
from scripts.train_baseline import FEATURE_COLUMNS, TARGET_COLUMN, build_model

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT_NAME = "bike-demand-training"
DEFAULT_MIN_NEW_TRAINING_ROWS = 100
DEFAULT_MAX_INFERENCE_MS = 250.0
DEFAULT_DRIFT_PSI_THRESHOLD = 0.25
LATENCY_BATCH_ROWS = 256
LATENCY_REPEATS = 5

NUMERICAL_FEATURES = ["temp", "hum", "windspeed"]
CATEGORICAL_FEATURES = {"weathersit": range(1, 5), "season": range(1, 5)}
PSI_BINS = 10


def training_table() -> Table:
    # Core reflection works with Airflow's SQLAlchemy 1.4 and the API's 2.x.
    return Table("training_stats", MetaData(), autoload_with=engine)


def env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def alert_ml(title: str, message: str, facts: dict[str, Any]) -> str:
    url = os.getenv("ML_ALERT_WEBHOOK_URL")
    if not url:
        logger.warning("ML_ALERT_WEBHOOK_URL not set; alert not sent: %s",
                       message)
        return "skipped"
    post_to_teams(
        url,
        build_adaptive_card(title=title, text=message, facts=facts,
                            link_url=os.getenv("MLFLOW_PUBLIC_URL"),
                            link_title="Open MLflow"),
    )
    return "sent"


def recent_max_psi() -> float | None:
    """Highest temp PSI over the last hour (view ``v_temp_psi``)."""
    with engine.connect() as connection:
        value = connection.execute(
            text(
                "SELECT max(psi) FROM v_temp_psi "
                "WHERE time > now() - interval '1 hour'"
            )
        ).scalar()
    return None if value is None else float(value)


def predicted_fingerprints() -> dict[str, str] | None:
    """Good-data files the prediction DAG has scored (path -> SHA-256).

    None when the prediction state is not configured (local runs, tests).
    """
    state = os.getenv("PREDICTION_STATE_FILE")
    if not state:
        return None
    path = Path(state)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get(
        "file_fingerprints", {}
    )


def load_data(bootstrap: bool = False) -> dict[str, Any]:
    """Build the training set; skip when too few new labelled rows.

    A good-data file is used only after the prediction DAG has scored it:
    archiving moves files out of good_data, and an unscored file would
    never reach the predictions table or the drift dashboard.
    """
    table = training_table()
    predicted = predicted_fingerprints()
    base = pd.read_csv(ROOT / "data/training/base.csv")
    test = pd.read_csv(ROOT / "data/training/test.csv")
    with engine.connect() as connection:
        # Rows used by finished runs are not "new" any more, so a rejected
        # candidate does not retrain on the same rows every schedule tick.
        # Pending (crashed) runs do not consume their rows.
        seen = {
            int(value)
            for ids in connection.execute(
                select(table.c.trained_ids).where(
                    table.c.lifecycle_status.in_(["promoted", "rejected"])
                )
            ).scalars()
            for value in ids
        }
    base_ids = set(base["instant"].astype(int))
    files: dict[str, str] = {}
    frames = [base]
    new_ids: set[int] = set()
    for folder in ["archived_data", "good_data"]:
        for path in sorted((ROOT / "data" / folder).rglob("*.csv")):
            if (
                folder == "good_data" and predicted is not None
                and predicted.get(str(path.resolve())) != file_digest(path)
            ):
                continue  # not scored yet; picked up by a later run
            frame = pd.read_csv(path)
            if TARGET_COLUMN not in frame or frame.empty:
                continue
            labels = pd.to_numeric(frame[TARGET_COLUMN], errors="coerce")
            if (labels.isna() | (labels < 0) | (labels % 1 != 0)).any():
                raise ValueError(f"Invalid target labels in {path.name}")
            frames.append(frame)
            if folder == "good_data":
                files[str(path)] = file_digest(path)
                new_ids |= set(frame["instant"].astype(int)) - seen - base_ids

    minimum = env_int("MIN_NEW_TRAINING_ROWS", DEFAULT_MIN_NEW_TRAINING_ROWS)
    if not bootstrap and len(new_ids) < minimum:
        return {
            "status": "skipped",
            "reason": f"{len(new_ids)} new labelled rows, need {minimum}",
            "new_rows": len(new_ids),
        }
    drift_psi = None
    if not bootstrap and os.getenv("RETRAIN_REQUIRE_DRIFT") == "true":
        threshold = env_float("DRIFT_PSI_THRESHOLD",
                              DEFAULT_DRIFT_PSI_THRESHOLD)
        drift_psi = recent_max_psi()
        if drift_psi is None or drift_psi < threshold:
            return {
                "status": "skipped",
                "reason": (
                    f"Enough data ({len(new_ids)} rows) but max temp PSI "
                    f"over the last hour is {drift_psi}, below {threshold}"
                ),
                "new_rows": len(new_ids),
            }

    train = pd.concat(frames, ignore_index=True).drop_duplicates(
        "instant", keep="last"
    )
    if set(train["instant"]) & set(test["instant"]):
        raise ValueError("Training data overlaps the reserved evaluation set")
    directory = ROOT / "data/training_runs" / str(time.time_ns())
    directory.mkdir(parents=True)
    train.to_csv(directory / "train.csv", index=False)
    return {
        "status": "ready",
        "train_path": str(directory / "train.csv"),
        "test_path": str(ROOT / "data/training/test.csv"),
        "files": files,
        "train_rows": len(train),
        "new_rows": len(new_ids),
        "drift_psi": drift_psi,
    }


def compute_statistics(frame: pd.DataFrame) -> dict[str, Any]:
    """Feature and target statistics used as the drift baseline.

    The temp histogram has fixed edges 0..1 so the PSI view in Postgres can
    bucket serving values with ``width_bucket(temp, 0, 1, 10)``.
    """
    numerical = {}
    for column in NUMERICAL_FEATURES:
        values = frame[column].astype(float)
        counts, edges = np.histogram(
            values.clip(0, 1), bins=PSI_BINS, range=(0, 1)
        )
        numerical[column] = {
            "mean": float(values.mean()),
            "std": float(values.std()),
            "bin_edges": [round(float(edge), 6) for edge in edges],
            "proportions": (counts / max(len(values), 1)).tolist(),
        }
    categorical = {}
    for column, categories in CATEGORICAL_FEATURES.items():
        shares = frame[column].astype(int).value_counts(normalize=True)
        categorical[column] = {
            str(category): float(shares.get(category, 0.0))
            for category in categories
        }
    result: dict[str, Any] = {
        "numerical": numerical,
        "categorical": categorical,
        "rows": int(len(frame)),
    }
    if TARGET_COLUMN in frame:
        target = frame[TARGET_COLUMN].astype(float)
        result["target"] = {
            TARGET_COLUMN: {
                "mean": float(target.mean()),
                "std": float(target.std()),
                "p05": float(target.quantile(0.05)),
                "p95": float(target.quantile(0.95)),
                "p99": float(target.quantile(0.99)),
            }
        }
    return result


def train_model(payload: dict[str, Any]) -> dict[str, Any]:
    configure_tracking()
    mlflow.set_experiment(EXPERIMENT_NAME)
    frame = pd.read_csv(payload["train_path"])
    features = frame[FEATURE_COLUMNS]
    # Same pipeline and hyperparameters as the first champion, so the
    # comparison measures the data, not a different model.
    model = build_model()
    with mlflow.start_run() as run:
        model.fit(features, frame[TARGET_COLUMN])
        regressor = model.named_steps["regressor"]
        mlflow.log_params(
            {
                "model_type": type(regressor).__name__,
                "max_iter": regressor.max_iter,
                "learning_rate": regressor.learning_rate,
                "max_leaf_nodes": regressor.max_leaf_nodes,
                "train_rows": len(frame),
                "new_rows": payload["new_rows"],
                "split": "fixed chronological test set",
            }
        )
        mlflow.log_metric("n_iter", regressor.n_iter_)
        example = features.head(5)
        result = mlflow.sklearn.log_model(
            model,
            name="model",
            registered_model_name=MODEL_NAME,
            signature=infer_signature(example, model.predict(example)),
            input_example=example,
        )
        version = str(result.registered_model_version)
    return {**payload, "run_id": run.info.run_id, "version": version}


def save_training_stats(payload: dict[str, Any]) -> dict[str, Any]:
    """Store the candidate's statistics as ``pending``.

    They only become the drift baseline when the candidate is promoted.
    """
    frame = pd.read_csv(payload["train_path"])
    statistics = compute_statistics(frame)
    configure_tracking()
    with mlflow.start_run(run_id=payload["run_id"]):
        mlflow.log_dict(statistics, "training_statistics.json")
    table = training_table()
    with engine.begin() as connection:
        existing = connection.execute(
            select(table.c.run_id).where(
                table.c.model_version == payload["version"]
            )
        ).first()
        if existing is not None:
            if existing[0] != payload["run_id"]:
                raise ValueError("Model version belongs to another MLflow run")
            return payload  # retry of this task
        connection.execute(
            insert(table).values(
                model_version=payload["version"],
                run_id=payload["run_id"],
                train_rows=len(frame),
                new_rows=payload["new_rows"],
                statistics=statistics,
                trained_ids=frame["instant"].astype(int).tolist(),
                input_files=payload["files"],
                is_champion=False,
                lifecycle_status="pending",
                created_at=datetime.now(timezone.utc),
            )
        )
    return payload


def rmse(y_true, y_pred) -> float:
    return float(mean_squared_error(y_true, y_pred) ** 0.5)


def median_latency_ms(model, sample: pd.DataFrame) -> float:
    model.predict(sample)  # warm-up
    durations = []
    for _ in range(LATENCY_REPEATS):
        start = time.perf_counter()
        model.predict(sample)
        durations.append((time.perf_counter() - start) * 1000)
    return float(stats.median(durations))


def evaluate_candidate(
    payload: dict[str, Any], max_inference_ms: float | None = None,
) -> dict[str, Any]:
    client = configure_tracking()
    test = pd.read_csv(payload["test_path"])
    features, target = test[FEATURE_COLUMNS], test[TARGET_COLUMN]
    candidate = mlflow.sklearn.load_model(
        f"models:/{MODEL_NAME}/{payload['version']}"
    )
    predictions = candidate.predict(features)
    candidate_rmse = rmse(target, predictions)
    latency = median_latency_ms(candidate, features.head(LATENCY_BATCH_ROWS))

    champion = get_champion_version(client)
    champion_version = str(champion.version) if champion else None
    champion_rmse = None
    if champion_version:
        champion_model = mlflow.sklearn.load_model(
            f"models:/{MODEL_NAME}/{champion_version}"
        )
        champion_rmse = rmse(target, champion_model.predict(features))

    threshold = (
        env_float("MAX_INFERENCE_MS", DEFAULT_MAX_INFERENCE_MS)
        if max_inference_ms is None else max_inference_ms
    )
    # No champion yet (first run): accept on latency alone.
    accurate = champion_rmse is None or candidate_rmse <= champion_rmse
    fast = latency < threshold
    accepted = accurate and fast
    metrics = {
        "candidate_rmse": candidate_rmse,
        "candidate_mae": float(mean_absolute_error(target, predictions)),
        "candidate_r2": float(r2_score(target, predictions)),
        "inference_ms_256_rows": latency,
        "latency_threshold_ms": threshold,
        "accepted": int(accepted),
    }
    if champion_rmse is not None:
        metrics["champion_rmse"] = champion_rmse
        metrics["rmse_improvement"] = champion_rmse - candidate_rmse
    problems = []
    if not accurate:
        problems.append(
            f"RMSE {candidate_rmse:.2f} is worse than champion "
            f"v{champion_version} RMSE {champion_rmse:.2f}"
        )
    if not fast:
        problems.append(
            f"inference {latency:.1f} ms is not below {threshold:.0f} ms"
        )
    reason = (
        "; ".join(problems) if problems else
        f"RMSE {candidate_rmse:.2f} vs champion "
        f"{'none' if champion_rmse is None else f'{champion_rmse:.2f}'}, "
        f"inference {latency:.1f} ms < {threshold:.0f} ms"
    )
    decision = "accepted" if accepted else "rejected"

    with mlflow.start_run(run_id=payload["run_id"]):
        mlflow.log_metrics(metrics)
        mlflow.set_tags({"promotion_decision": decision,
                         "evaluation_reason": reason})
    client.set_model_version_tag(MODEL_NAME, payload["version"],
                                 "promotion_decision", decision)
    client.set_model_version_tag(MODEL_NAME, payload["version"],
                                 "evaluation_reason", reason)

    table = training_table()
    values = {
        "candidate_rmse": candidate_rmse,
        "candidate_mae": metrics["candidate_mae"],
        "candidate_r2": metrics["candidate_r2"],
        "champion_version": champion_version,
        "champion_rmse": champion_rmse,
        "inference_ms": latency,
        "evaluation_reason": reason,
    }
    if not accepted:
        values["lifecycle_status"] = "rejected"
    with engine.begin() as connection:
        result = connection.execute(
            update(table)
            .where(table.c.model_version == payload["version"])
            .values(**values)
        )
        if result.rowcount != 1:
            raise RuntimeError("Candidate training statistics are missing")

    alert = None
    if not accepted:
        alert = alert_ml(
            "Bike demand model: promotion rejected",
            f"Candidate v{payload['version']} was not promoted: {reason}.",
            {
                "Candidate": f"v{payload['version']}",
                "Candidate RMSE": f"{candidate_rmse:.2f}",
                "Champion": f"v{champion_version}" if champion_version
                else "none",
                "Champion RMSE": "n/a" if champion_rmse is None
                else f"{champion_rmse:.2f}",
                "Inference (256 rows)": f"{latency:.1f} ms",
                "MLflow run": payload["run_id"],
            },
        )
    return {
        **payload,
        "accepted": accepted,
        "previous_champion": champion_version,
        "metrics": metrics,
        "reason": reason,
        "alert": alert,
    }


def promote_to_champion(payload: dict[str, Any]) -> dict[str, Any]:
    if not payload["accepted"]:
        raise ValueError("Cannot promote a rejected candidate")
    client = configure_tracking()
    client.set_registered_model_alias(
        MODEL_NAME, CHAMPION_ALIAS, payload["version"]
    )
    try:
        table = training_table()
        with engine.begin() as connection:
            connection.execute(
                update(table)
                .where(table.c.is_champion.is_(True))
                .values(is_champion=False)
            )
            result = connection.execute(
                update(table)
                .where(table.c.model_version == payload["version"])
                .values(
                    is_champion=True,
                    lifecycle_status="promoted",
                    promoted_at=datetime.now(timezone.utc),
                )
            )
            if result.rowcount != 1:
                raise RuntimeError("Candidate training statistics are missing")
    except Exception:
        # Keep MLflow and the drift baseline pointing at the same version.
        if payload["previous_champion"]:
            client.set_registered_model_alias(
                MODEL_NAME, CHAMPION_ALIAS, payload["previous_champion"]
            )
        else:
            client.delete_registered_model_alias(MODEL_NAME, CHAMPION_ALIAS)
        raise
    return {**payload, "promoted": True}


def notify_api_reload(payload: dict[str, Any]) -> dict[str, Any]:
    url = os.getenv("TRAINING_API_URL", "http://api:8000").rstrip("/")
    response = requests.post(f"{url}/reload-model", timeout=60)
    response.raise_for_status()
    result = response.json()
    if result.get("model_version") != payload["version"]:
        raise RuntimeError(
            f"API serves v{result.get('model_version')}, "
            f"expected v{payload['version']}"
        )
    return result


def archive_data(payload: dict[str, Any]) -> dict[str, Any]:
    if not payload.get("promoted"):
        raise ValueError(
            "Only successfully promoted training data can be archived"
        )
    # Retry-safe: never archive a file whose content changed since training.
    directory = ROOT / "data/archived_data" / f"v{payload['version']}"
    directory.mkdir(parents=True, exist_ok=True)
    archived = []
    for filename, digest in payload["files"].items():
        source = Path(filename)
        if not source.exists() or file_digest(source) != digest:
            continue
        source.replace(directory / source.name)
        archived.append(source.name)
    return {"archived": archived, "model_version": payload["version"]}


def run_training(
    bootstrap: bool = False, max_inference_ms: float | None = None,
    reload_api: bool = True,
) -> dict[str, Any]:
    """Run the whole DAG in one process (bootstrap and local checks)."""
    payload = load_data(bootstrap)
    if payload["status"] == "skipped":
        return payload
    payload = save_training_stats(train_model(payload))
    payload = evaluate_candidate(payload, max_inference_ms)
    if payload["accepted"]:
        payload = promote_to_champion(payload)
        if reload_api:
            try:
                payload["reload"] = notify_api_reload(payload)
            except requests.RequestException as exc:
                payload["reload"] = f"API not reloaded: {exc}"
        payload["archive_result"] = archive_data(payload)
    return payload
