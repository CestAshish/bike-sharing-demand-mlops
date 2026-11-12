"""Training statistics: the drift baseline of each trained model.

``compute_statistics`` summarises the features and the target of a training
set; ``save_training_stats`` stores them in the ``training_stats`` table as
``pending``. A row only becomes the drift baseline once its model version is
promoted to @champion (training DAG, next step). The database is accessed
with SQLAlchemy Core only: Airflow's image ships SQLAlchemy 1.4, so the API's
2.0 ORM models must not be imported here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import mlflow
import numpy as np
import pandas as pd
from sqlalchemy import MetaData, Table, insert, select

from app.database.session import engine
from app.model_registry import configure_tracking
from scripts.train_baseline import TARGET_COLUMN

NUMERICAL_FEATURES = ["temp", "hum", "windspeed"]
CATEGORICAL_FEATURES = {"weathersit": range(1, 5), "season": range(1, 5)}
PSI_BINS = 10


def training_table() -> Table:
    # Core reflection works with Airflow's SQLAlchemy 1.4 and the API's 2.x.
    return Table("training_stats", MetaData(), autoload_with=engine)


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
