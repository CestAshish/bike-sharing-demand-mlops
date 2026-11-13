from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, insert, select

from app.database.models import Base, TrainingStat
from app.training import lifecycle
from dags import training_dag


def make_frame(start: int, rows: int, seed: int, warm: bool = False):
    rng = np.random.default_rng(seed)
    hr = np.arange(start, start + rows) % 24
    temp = rng.uniform(0.5, 0.9, rows) if warm else rng.uniform(0.1, 0.6, rows)
    frame = pd.DataFrame({
        "instant": np.arange(start, start + rows),
        "dteday": "2012-01-01",
        "season": rng.integers(1, 5, rows),
        "yr": 1,
        "mnth": rng.integers(1, 13, rows),
        "hr": hr,
        "holiday": 0,
        "weekday": rng.integers(0, 7, rows),
        "workingday": 1,
        "weathersit": rng.choice([1, 1, 1, 2, 3], rows),
        "temp": temp,
        "atemp": temp,
        "hum": rng.uniform(0.2, 0.9, rows),
        "windspeed": rng.uniform(0, 0.5, rows),
    })
    peak = np.where(np.isin(hr, [8, 17, 18]), 300, 60)
    frame["cnt"] = (peak + 200 * temp + rng.normal(0, 10, rows)).clip(0)
    frame["cnt"] = frame["cnt"].round().astype(int)
    return frame


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'train.db').as_posix()}")
    Base.metadata.create_all(engine)
    training = tmp_path / "data/training"
    training.mkdir(parents=True)
    make_frame(1, 400, seed=1).to_csv(training / "base.csv", index=False)
    make_frame(5000, 300, seed=2, warm=True).to_csv(
        training / "test.csv", index=False
    )
    (tmp_path / "data/good_data").mkdir()
    monkeypatch.setattr(lifecycle, "ROOT", tmp_path)
    monkeypatch.setattr(lifecycle, "engine", engine)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", (tmp_path / "mlruns").as_uri())
    monkeypatch.setenv("MIN_NEW_TRAINING_ROWS", "50")
    monkeypatch.delenv("ML_ALERT_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("RETRAIN_REQUIRE_DRIFT", raising=False)
    monkeypatch.delenv("PREDICTION_STATE_FILE", raising=False)
    return tmp_path, engine


def add_good_file(root: Path, name: str, frame: pd.DataFrame) -> Path:
    path = root / "data/good_data" / name
    frame.to_csv(path, index=False)
    return path


def rows(engine):
    with engine.connect() as connection:
        return connection.execute(
            select(TrainingStat.__table__).order_by(TrainingStat.id)
        ).mappings().all()


def test_statistics_have_fixed_temp_bins_and_all_categories():
    frame = make_frame(1, 200, seed=3)
    stats = lifecycle.compute_statistics(frame)
    temp = stats["numerical"]["temp"]
    assert temp["bin_edges"][0] == 0 and temp["bin_edges"][-1] == 1
    assert len(temp["proportions"]) == 10
    assert sum(temp["proportions"]) == pytest.approx(1)
    assert set(stats["categorical"]["weathersit"]) == {"1", "2", "3", "4"}
    assert stats["categorical"]["weathersit"]["4"] == 0
    assert stats["target"]["cnt"]["p99"] >= stats["target"]["cnt"]["mean"]
    assert stats["rows"] == 200


def test_skips_until_enough_new_rows(workspace):
    root, _ = workspace
    add_good_file(root, "a.csv", make_frame(1000, 20, seed=4))
    result = lifecycle.load_data()
    assert result["status"] == "skipped"
    assert "20 new labelled rows, need 50" in result["reason"]


def test_rows_of_rejected_runs_are_not_new_again(workspace):
    root, engine = workspace
    add_good_file(root, "a.csv", make_frame(1000, 60, seed=4))
    with engine.begin() as connection:
        connection.execute(insert(TrainingStat.__table__).values(
            model_version="9", run_id="r", train_rows=1, new_rows=60,
            statistics={}, trained_ids=list(range(1000, 1060)),
            input_files={}, lifecycle_status="rejected",
        ))
    assert lifecycle.load_data()["status"] == "skipped"


def test_training_rows_overlapping_test_set_fail(workspace):
    root, _ = workspace
    add_good_file(root, "leak.csv", make_frame(5000, 60, seed=5))
    with pytest.raises(ValueError, match="overlaps"):
        lifecycle.load_data()


def test_drift_gate_requires_high_psi(workspace, monkeypatch):
    root, _ = workspace
    add_good_file(root, "a.csv", make_frame(1000, 60, seed=4))
    monkeypatch.setenv("RETRAIN_REQUIRE_DRIFT", "true")
    monkeypatch.setattr(lifecycle, "recent_max_psi", lambda: 0.05)
    assert lifecycle.load_data()["status"] == "skipped"
    monkeypatch.setattr(lifecycle, "recent_max_psi", lambda: 0.4)
    assert lifecycle.load_data()["status"] == "ready"


def test_bootstrap_then_retrain_promotes_and_archives(workspace, monkeypatch):
    root, engine = workspace
    first = lifecycle.run_training(bootstrap=True, reload_api=False)
    assert first["version"] == "1" and first["promoted"]
    assert first["previous_champion"] is None

    # Warm rows resemble the warm test period, so the candidate improves.
    good = add_good_file(root, "warm.csv", make_frame(2000, 200, seed=6,
                                                      warm=True))
    second = lifecycle.run_training(reload_api=False)
    assert second["version"] == "2"
    assert second["accepted"], second["reason"]
    assert second["metrics"]["candidate_rmse"] <= (
        second["metrics"]["champion_rmse"]
    )
    assert not good.exists()
    assert (root / "data/archived_data/v2/warm.csv").exists()

    client = lifecycle.configure_tracking()
    champion = client.get_model_version_by_alias("BikeDemand", "champion")
    assert str(champion.version) == "2"
    stored = rows(engine)
    assert [row["lifecycle_status"] for row in stored] == ["promoted"] * 2
    assert [row["is_champion"] for row in stored] == [False, True]
    assert stored[1]["new_rows"] == 200
    assert stored[1]["champion_version"] == "1"

    # Nothing new since v2: the next scheduled run skips.
    assert lifecycle.load_data()["status"] == "skipped"


def test_rejected_candidate_is_logged_alerted_and_not_promoted(
    workspace, monkeypatch,
):
    root, engine = workspace
    lifecycle.run_training(bootstrap=True, reload_api=False)
    add_good_file(root, "more.csv", make_frame(2000, 60, seed=7))
    alerts = []
    monkeypatch.setenv("ML_ALERT_WEBHOOK_URL", "https://example.test/ml")
    monkeypatch.setattr(lifecycle, "post_to_teams",
                        lambda url, message: alerts.append((url, message)))

    # An impossible latency budget forces a rejection.
    result = lifecycle.run_training(max_inference_ms=0.0, reload_api=False)

    assert result["accepted"] is False
    assert "inference" in result["reason"]
    assert result["alert"] == "sent"
    card = alerts[0][1]["attachments"][0]["content"]
    assert "promotion rejected" in card["body"][0]["text"]
    client = lifecycle.configure_tracking()
    assert client.get_model_version_by_alias(
        "BikeDemand", "champion"
    ).version in ("1", 1)
    version = client.get_model_version("BikeDemand", "2")
    assert version.tags["promotion_decision"] == "rejected"
    assert [row["lifecycle_status"] for row in rows(engine)] == [
        "promoted", "rejected",
    ]
    assert (root / "data/good_data/more.csv").exists()
    # The rejected rows are consumed, so training does not loop on them.
    assert lifecycle.load_data()["status"] == "skipped"


def test_failed_db_promotion_rolls_back_alias(workspace, monkeypatch):
    lifecycle.run_training(bootstrap=True, reload_api=False)
    client = lifecycle.configure_tracking()
    payload = {"accepted": True, "version": "1", "previous_champion": None}
    monkeypatch.setattr(lifecycle, "training_table",
                        lambda: (_ for _ in ()).throw(RuntimeError("db")))
    with pytest.raises(RuntimeError):
        lifecycle.promote_to_champion(payload)
    from app.model_registry import get_champion_version
    assert get_champion_version(client) is None


def test_reload_must_report_the_promoted_version(monkeypatch):
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"model_version": "3"}

    monkeypatch.setattr(lifecycle.requests, "post",
                        lambda url, timeout: Response())
    assert lifecycle.notify_api_reload({"version": "3"})["model_version"]
    with pytest.raises(RuntimeError, match="expected v4"):
        lifecycle.notify_api_reload({"version": "4"})


def test_archive_requires_promotion_and_skips_changed_files(tmp_path,
                                                            monkeypatch):
    with pytest.raises(ValueError, match="promoted"):
        lifecycle.archive_data({"version": "1", "files": {}})
    monkeypatch.setattr(lifecycle, "ROOT", tmp_path)
    path = tmp_path / "changed.csv"
    path.write_text("new content")
    result = lifecycle.archive_data({
        "promoted": True, "version": "2", "files": {str(path): "old"},
    })
    assert result["archived"] == [] and path.exists()


def test_training_dag_shape():
    assert training_dag.DAG_ID == "bike_model_training"
    assert training_dag.TASK_IDS[0] == "load_data"
    source = Path(training_dag.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    assert "notify_api_reload_task(promoted)" in source
    assert "archive_data_task(promoted)" in source
    task_ids = {
        keyword.value.value
        for node in ast.walk(tree) if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "task_id" and isinstance(keyword.value, ast.Constant)
    }
    assert task_ids == set(training_dag.TASK_IDS)
    # Payloads hold None values; per-key XComs reject them in Airflow 3.0.
    single_output = [
        node for node in ast.walk(tree) if isinstance(node, ast.Call)
        and any(k.arg == "multiple_outputs" and k.value.value is False
                for k in node.keywords)
    ]
    assert len(single_output) == len(training_dag.TASK_IDS)
    with pytest.raises(training_dag.AirflowSkipException):
        training_dag.skip_unless_accepted({"accepted": False, "reason": "x"})


def test_only_files_already_scored_by_prediction_dag_are_used(
    workspace, monkeypatch,
):
    import hashlib
    import json

    root, _ = workspace
    scored = add_good_file(root, "scored.csv", make_frame(1000, 60, seed=4))
    add_good_file(root, "waiting.csv", make_frame(1100, 60, seed=8))
    state = root / "processed_files.json"
    state.write_text(json.dumps({"file_fingerprints": {
        str(scored.resolve()): hashlib.sha256(scored.read_bytes()).hexdigest()
    }}))
    monkeypatch.setenv("PREDICTION_STATE_FILE", str(state))

    result = lifecycle.load_data()

    assert result["status"] == "ready"
    assert list(result["files"]) == [str(scored)]
    assert result["new_rows"] == 60
