from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path

import joblib
import pytest

# Point the API at a throwaway SQLite file before app.database.session is
# imported, so tests never touch a developer's local database.
_TEST_DB = Path(tempfile.mkdtemp()) / "test_predictions.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB.as_posix()}"

MODEL_FIXTURE = Path(__file__).resolve().parents[1] / "models" / (
    "bike_demand_model.pkl"
)


@lru_cache(maxsize=1)
def baseline_model():
    return joblib.load(MODEL_FIXTURE)


@pytest.fixture(autouse=True)
def fake_champion(monkeypatch):
    """Serve the committed baseline pickle as champion version "test"."""
    from app.api import main
    from app.model_registry import LoadedModel

    model = baseline_model()

    def load():
        return LoadedModel(
            model=model, name="BikeDemand", version="test", run_id="run-test",
        )

    monkeypatch.setattr(main, "load_champion", load)
    monkeypatch.setattr(main, "current_model", None)
    return load
