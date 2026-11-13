from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from threading import Lock
from typing import Any, Optional

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Base, Prediction
from app.database.session import DATABASE_URL, engine, get_db
from app.model_registry import LoadedModel, load_champion

logger = logging.getLogger(__name__)

FEATURE_COLUMNS = [
    "season",
    "yr",
    "mnth",
    "hr",
    "holiday",
    "weekday",
    "workingday",
    "weathersit",
    "temp",
    "atemp",
    "hum",
    "windspeed",
]

# The serving model. /reload-model replaces the reference under a lock; a
# request reads it once, so in-flight requests finish on the old model.
current_model: LoadedModel | None = None
last_load_error: str | None = None
reload_lock = Lock()


class BikeDemandFeatures(BaseModel):
    season: int = Field(..., ge=1, le=4)
    yr: int = Field(..., ge=0, le=1)
    mnth: int = Field(..., ge=1, le=12)
    hr: int = Field(..., ge=0, le=23)
    holiday: int = Field(..., ge=0, le=1)
    weekday: int = Field(..., ge=0, le=6)
    workingday: int = Field(..., ge=0, le=1)
    weathersit: int = Field(..., ge=1, le=4)
    temp: float = Field(
        ..., ge=0, le=50.0 / 41.0,
        description="Temperature in Celsius divided by 41 (up to 50 Celsius)",
    )
    atemp: float = Field(..., ge=0, le=1)
    hum: float = Field(..., ge=0, le=1)
    windspeed: float = Field(..., ge=0, le=1)


class PredictionRequest(BaseModel):
    features: list[BikeDemandFeatures] = Field(..., min_length=1)
    source: str = Field(default="webapp", pattern="^(webapp|scheduled)$")


class PredictionItem(BaseModel):
    prediction: float
    features: BikeDemandFeatures


class PredictionResponse(BaseModel):
    model_config = {"protected_namespaces": ()}

    model_name: str
    model_version: str
    predictions: list[PredictionItem]


class PastPredictionItem(BaseModel):
    id: int
    prediction: float
    source: str
    model_name: str
    model_version: Optional[str] = None
    features: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True, "protected_namespaces": ()}


class PastPredictionsResponse(BaseModel):
    predictions: list[PastPredictionItem]


class ModelStatus(BaseModel):
    model_config = {"protected_namespaces": ()}

    loaded: bool
    model_name: Optional[str] = None
    model_version: Optional[str] = None
    run_id: Optional[str] = None
    loaded_at: Optional[datetime] = None
    error: Optional[str] = None


def model_status() -> ModelStatus:
    if current_model is None:
        return ModelStatus(loaded=False, error=last_load_error)
    return ModelStatus(loaded=True, **current_model.status())


def load_serving_model() -> LoadedModel:
    """Load the champion first, then swap; a failed load keeps the old one."""
    global current_model, last_load_error
    with reload_lock:
        try:
            loaded = load_champion()
        except Exception as exc:
            last_load_error = f"{type(exc).__name__}: {exc}"
            raise
        current_model = loaded
        last_load_error = None
        return loaded


@asynccontextmanager
async def lifespan(app: FastAPI):
    if DATABASE_URL.startswith("sqlite"):
        # Local runs and tests only; Postgres is migrated by Alembic.
        Base.metadata.create_all(bind=engine)
    try:
        load_serving_model()
    except Exception:
        # Start anyway: /health stays up and /predict answers 503 until the
        # bootstrap or training DAG registers a champion and reloads us.
        logger.warning("No champion loaded at startup: %s", last_load_error)
    yield


app = FastAPI(
    title="Bike Sharing Demand API",
    description=(
        "Predict hourly bike rental demand from weather and calendar data."
    ),
    version="1.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "healthy"}


@app.get("/model-status", response_model=ModelStatus)
def get_model_status() -> ModelStatus:
    return model_status()


@app.post("/reload-model", response_model=ModelStatus)
def reload_model() -> ModelStatus:
    try:
        load_serving_model()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Reload failed, previous model kept: {last_load_error}",
        ) from exc
    return model_status()


@app.post("/predict", response_model=PredictionResponse)
def predict(
    request: PredictionRequest,
    db: Session = Depends(get_db),
) -> PredictionResponse:
    serving = current_model
    if serving is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No champion model loaded; run the bootstrap or training",
        )

    rows = [item.model_dump() for item in request.features]
    data = pd.DataFrame(rows, columns=FEATURE_COLUMNS)

    try:
        raw_predictions = serving.model.predict(data)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Prediction failed: {exc}",
        ) from exc

    predictions = []
    for prediction, features in zip(raw_predictions, request.features):
        prediction_value = float(prediction)
        predictions.append(
            PredictionItem(prediction=prediction_value, features=features)
        )
        db.add(
            Prediction(
                prediction=prediction_value,
                source=request.source,
                model_name=serving.name,
                model_version=serving.version,
                features=features.model_dump(),
            )
        )

    db.commit()

    return PredictionResponse(
        model_name=serving.name,
        model_version=serving.version,
        predictions=predictions,
    )


@app.get("/past-predictions", response_model=PastPredictionsResponse)
def past_predictions(
    source: str = Query(default="all", pattern="^(webapp|scheduled|all)$"),
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    model_version: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> PastPredictionsResponse:
    query = select(Prediction)

    if source != "all":
        query = query.where(Prediction.source == source)
    if start_date is not None:
        query = query.where(Prediction.created_at >= start_date)
    if end_date is not None:
        query = query.where(Prediction.created_at <= end_date)
    if model_version is not None:
        query = query.where(Prediction.model_version == model_version)

    query = query.order_by(Prediction.created_at.desc()).limit(limit)
    rows = db.execute(query).scalars().all()

    return PastPredictionsResponse(
        predictions=[PastPredictionItem.model_validate(row) for row in rows]
    )
