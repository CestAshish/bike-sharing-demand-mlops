"""MLflow registry access shared by the API and the training pipeline.

The production model is whatever version carries the ``@champion`` alias of
the registered model ``MODEL_REGISTRY_NAME`` (default ``BikeDemand``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import mlflow
import mlflow.sklearn
from mlflow.entities.model_registry import ModelVersion
from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

MODEL_NAME = os.getenv("MODEL_REGISTRY_NAME", "BikeDemand")
CHAMPION_ALIAS = "champion"
DEFAULT_TRACKING_URI = "http://mlflow:5000"


class ChampionNotFound(RuntimeError):
    pass


@dataclass
class LoadedModel:
    model: Any
    name: str
    version: str
    run_id: str | None
    loaded_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def status(self) -> dict[str, Any]:
        return {
            "model_name": self.name,
            "model_version": self.version,
            "run_id": self.run_id,
            "loaded_at": self.loaded_at.isoformat(),
        }


def configure_tracking() -> MlflowClient:
    uri = os.getenv("MLFLOW_TRACKING_URI", DEFAULT_TRACKING_URI)
    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri(uri)
    return MlflowClient(tracking_uri=uri, registry_uri=uri)


def is_missing_champion(exc: MlflowException) -> bool:
    if exc.error_code == "RESOURCE_DOES_NOT_EXIST":
        return True
    return (
        exc.error_code == "INVALID_PARAMETER_VALUE"
        and f"alias {CHAMPION_ALIAS} not found" in str(exc)
    )


def get_champion_version(client: MlflowClient) -> ModelVersion | None:
    try:
        return client.get_model_version_by_alias(MODEL_NAME, CHAMPION_ALIAS)
    except MlflowException as exc:
        if is_missing_champion(exc):
            return None
        raise


def load_champion() -> LoadedModel:
    client = configure_tracking()
    version = get_champion_version(client)
    if version is None:
        raise ChampionNotFound(
            f"No model version of {MODEL_NAME} has the @{CHAMPION_ALIAS} "
            "alias; run python -m scripts.bootstrap_champion"
        )
    # Load the resolved version number, not the alias, so the version we
    # report is the one we serve even if the alias moves during the load.
    model = mlflow.sklearn.load_model(
        f"models:/{MODEL_NAME}/{version.version}"
    )
    return LoadedModel(
        model=model,
        name=MODEL_NAME,
        version=str(version.version),
        run_id=version.run_id,
    )
