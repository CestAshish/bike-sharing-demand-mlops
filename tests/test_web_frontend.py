from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND = PROJECT_ROOT / "frontend"
DOCKERFILE = PROJECT_ROOT / "docker" / "web.Dockerfile"
NGINX = PROJECT_ROOT / "docker" / "web.nginx.conf.template"


def test_web_app_has_prediction_and_history_pages() -> None:
    assert (FRONTEND / "src/pages/PredictPage.tsx").exists()
    assert (FRONTEND / "src/pages/SinglePrediction.tsx").exists()
    assert (FRONTEND / "src/pages/BatchPrediction.tsx").exists()
    assert (FRONTEND / "src/pages/HistoryPage.tsx").exists()


def test_web_image_builds_react_and_serves_it_with_nginx() -> None:
    content = DOCKERFILE.read_text(encoding="utf-8")
    assert content.startswith("# React web app")
    assert "FROM node:22-alpine AS build" in content
    assert "npm ci" in content and "npm run build" in content
    assert "FROM nginx:1.29-alpine" in content
    assert "HEALTHCHECK" in content


def test_web_image_does_not_copy_model_or_database() -> None:
    content = DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY models" not in content
    assert "COPY data" not in content
    assert "DATABASE_URL" not in content


def test_nginx_forwards_api_calls_to_fastapi() -> None:
    content = NGINX.read_text(encoding="utf-8")
    assert "location /api/" in content
    assert "proxy_pass ${API_BASE_URL}/;" in content
    assert "try_files $uri /index.html;" in content


def test_frontend_only_talks_to_the_api() -> None:
    api = (FRONTEND / "src/lib/api.ts").read_text(encoding="utf-8")
    assert '"/api"' in api
    for endpoint in ("/predict", "/past-predictions", "/model-status"):
        assert endpoint in api
    for path in (FRONTEND / "src").rglob("*.ts*"):
        source = path.read_text(encoding="utf-8").lower()
        assert "postgres" not in source
        assert "joblib" not in source


def test_dependencies_are_locked_for_reproducible_builds() -> None:
    assert (FRONTEND / "package-lock.json").exists()
    assert "node_modules" in (FRONTEND / ".gitignore").read_text()
    assert "frontend/node_modules/" in (
        PROJECT_ROOT / ".dockerignore"
    ).read_text()
