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
    assert body["model_name"] == "bike_demand_hist_gradient_boosting_v1"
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
