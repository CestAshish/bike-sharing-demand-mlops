from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

try:
    from airflow.exceptions import AirflowSkipException
    from airflow.sdk import DAG, task
except ImportError:  # pragma: no cover - Airflow is installed in Docker.
    DAG = None
    task = None

    class AirflowSkipException(Exception):
        pass


DAG_ID = "bike_model_training"
SCHEDULE = "*/10 * * * *"
TASK_IDS = [
    "load_data",
    "train_model",
    "save_training_stats",
    "evaluate_candidate",
    "promote_to_champion",
    "notify_api_reload",
    "archive_data",
]


def skip_unless_ready(payload: dict[str, Any]) -> dict[str, Any]:
    if payload["status"] == "skipped":
        raise AirflowSkipException(payload["reason"])
    return payload


def skip_unless_accepted(payload: dict[str, Any]) -> dict[str, Any]:
    # Skipping (not failing) also skips reload and archive downstream.
    if not payload["accepted"]:
        raise AirflowSkipException(payload["reason"])
    return payload


if DAG is not None and task is not None:
    # Imported here so the module stays importable without Airflow/MLflow.
    from app.training import lifecycle

    # Every task passes one dict along. multiple_outputs=False keeps it a
    # single XCom: with the inferred True, Airflow 3.0 pushes each key
    # separately and rejects keys whose value is None.
    with DAG(
        dag_id=DAG_ID,
        description="Retrain on new good data; promote if it beats @champion.",
        schedule=SCHEDULE,
        start_date=datetime(2026, 1, 1),
        catchup=False,
        max_active_runs=1,
        default_args={"retries": 1, "retry_delay": timedelta(seconds=15)},
        tags=["bike-sharing", "training", "mlflow"],
    ) as training_dag:

        @task(task_id="load_data", multiple_outputs=False)
        def load_data_task() -> dict[str, Any]:
            return skip_unless_ready(lifecycle.load_data())

        @task(task_id="train_model", multiple_outputs=False)
        def train_model_task(payload: dict[str, Any]) -> dict[str, Any]:
            return lifecycle.train_model(payload)

        @task(task_id="save_training_stats", multiple_outputs=False)
        def save_training_stats_task(payload: dict[str, Any]) -> dict:
            return lifecycle.save_training_stats(payload)

        # No retry: a rejected evaluation sends an ML alert, and a retry
        # would send it twice.
        @task(task_id="evaluate_candidate", retries=0, multiple_outputs=False)
        def evaluate_candidate_task(payload: dict[str, Any]) -> dict:
            result = lifecycle.evaluate_candidate(payload)
            print(json.dumps(result["metrics"], indent=2))
            return result

        @task(task_id="promote_to_champion", multiple_outputs=False)
        def promote_to_champion_task(payload: dict[str, Any]) -> dict:
            return lifecycle.promote_to_champion(skip_unless_accepted(payload))

        @task(task_id="notify_api_reload", multiple_outputs=False)
        def notify_api_reload_task(payload: dict[str, Any]) -> dict:
            return lifecycle.notify_api_reload(payload)

        @task(task_id="archive_data", multiple_outputs=False)
        def archive_data_task(payload: dict[str, Any]) -> dict:
            return lifecycle.archive_data(payload)

        loaded = load_data_task()
        trained = train_model_task(loaded)
        saved = save_training_stats_task(trained)
        evaluated = evaluate_candidate_task(saved)
        promoted = promote_to_champion_task(evaluated)
        notify_api_reload_task(promoted)
        archive_data_task(promoted)
else:
    training_dag = None
