from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from app.api.main import app


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_predict_endpoint_returns_prediction() -> None:
    payload = {
        "features": [
            {
                "season": 1,
                "yr": 1,
                "mnth": 1,
                "hr": 8,
                "holiday": 0,
                "weekday": 1,
                "workingday": 1,
                "weathersit": 1,
                "temp": 0.24,
                "atemp": 0.28,
                "hum": 0.6,
                "windspeed": 0.2,
            }
        ],
        "source": "webapp",
    }

    with TestClient(app) as client:
        response = client.post("/predict", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["model_name"] == "BikeDemand"
    assert body["model_version"] == "test"
    assert len(body["predictions"]) == 1
    assert body["predictions"][0]["prediction"] > 0


@pytest.mark.parametrize("celsius", [41.0, 45.0, 50.0])
def test_predict_accepts_supported_temperature_range(celsius) -> None:
    features = {
        "season": 2, "yr": 1, "mnth": 7, "hr": 8,
        "holiday": 0, "weekday": 1, "workingday": 1,
        "weathersit": 1, "temp": celsius / 41.0,
        "atemp": 0.5, "hum": 0.6, "windspeed": 0.2,
    }
    with TestClient(app) as client:
        response = client.post("/predict", json={"features": [features]})
    assert response.status_code == 200
    assert response.json()["predictions"][0]["features"]["temp"] == (
        celsius / 41.0
    )


def test_predict_rejects_temperature_above_supported_range() -> None:
    with TestClient(app) as client:
        response = client.post("/predict", json={"features": [{
            "season": 2, "yr": 1, "mnth": 7, "hr": 8,
            "holiday": 0, "weekday": 1, "workingday": 1,
            "weathersit": 1, "temp": 51.0 / 41.0,
            "atemp": 0.5, "hum": 0.6, "windspeed": 0.2,
        }]})
    assert response.status_code == 422


FEATURES = {
    "season": 2, "yr": 1, "mnth": 7, "hr": 8,
    "holiday": 0, "weekday": 1, "workingday": 1,
    "weathersit": 1, "temp": 0.6, "atemp": 0.5, "hum": 0.6, "windspeed": 0.2,
}


def test_prediction_rows_store_model_version() -> None:
    with TestClient(app) as client:
        client.post("/predict", json={"features": [FEATURES]})
        response = client.get(
            "/past-predictions", params={"model_version": "test", "limit": 1},
        )
    rows = response.json()["predictions"]
    assert rows and rows[0]["model_version"] == "test"


def test_api_starts_without_champion_and_predict_is_503(monkeypatch) -> None:
    from app.api import main
    from app.model_registry import ChampionNotFound

    def missing():
        raise ChampionNotFound("no champion")

    monkeypatch.setattr(main, "load_champion", missing)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        status = client.get("/model-status").json()
        response = client.post("/predict", json={"features": [FEATURES]})
    assert status["loaded"] is False
    assert "no champion" in status["error"]
    assert response.status_code == 503


def test_reload_swaps_model_and_failed_reload_keeps_old(
    monkeypatch, fake_champion,
) -> None:
    from app.api import main
    from app.model_registry import LoadedModel

    with TestClient(app) as client:
        assert client.get("/model-status").json()["model_version"] == "test"

        model = fake_champion().model
        monkeypatch.setattr(main, "load_champion", lambda: LoadedModel(
            model=model, name="BikeDemand", version="7", run_id="run-7",
        ))
        reloaded = client.post("/reload-model").json()
        assert reloaded["model_version"] == "7"

        def broken():
            raise RuntimeError("registry down")

        monkeypatch.setattr(main, "load_champion", broken)
        failed = client.post("/reload-model")
        status = client.get("/model-status").json()
        body = client.post("/predict", json={"features": [FEATURES]}).json()
    assert failed.status_code == 503
    assert status["model_version"] == "7"
    assert body["model_version"] == "7"
