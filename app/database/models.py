from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import JSON

# JSONB in Postgres (what the migrations create); plain JSON for SQLite tests.
JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    prediction: Mapped[float] = mapped_column(Float, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(32), index=True)
    features: Mapped[dict] = mapped_column(JSONType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
        nullable=False,
        index=True,
    )


class IngestionStat(Base):
    __tablename__ = "ingestion_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    file_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    valid_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    invalid_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    invalid_percent: Mapped[float] = mapped_column(Float, nullable=False)
    criticality: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
    )
    missing_columns: Mapped[list] = mapped_column(JSONType, nullable=False)
    error_counts: Mapped[dict] = mapped_column(JSONType, nullable=False)
    gx_success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    gx_failed_expectations: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    gx_report_path: Mapped[str | None] = mapped_column(String(1024))
    report_url: Mapped[str | None] = mapped_column(String(1024))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
        nullable=False,
        index=True,
    )


class TrainingStat(Base):
    """Mirror of migration 0003 for SQLite tests and local runs.

    The training pipeline itself uses Core reflection, not this class.
    """

    __tablename__ = "training_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    model_version: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True,
    )
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
        nullable=False,
    )
    train_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    new_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    statistics: Mapped[dict] = mapped_column(JSONType, nullable=False)
    trained_ids: Mapped[list] = mapped_column(JSONType, nullable=False)
    input_files: Mapped[dict] = mapped_column(JSONType, nullable=False)
    candidate_rmse: Mapped[float | None] = mapped_column(Float)
    candidate_mae: Mapped[float | None] = mapped_column(Float)
    candidate_r2: Mapped[float | None] = mapped_column(Float)
    champion_version: Mapped[str | None] = mapped_column(String(32))
    champion_rmse: Mapped[float | None] = mapped_column(Float)
    inference_ms: Mapped[float | None] = mapped_column(Float)
    evaluation_reason: Mapped[str | None] = mapped_column(Text)
    lifecycle_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending",
    )
    is_champion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
    )
    promoted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )
