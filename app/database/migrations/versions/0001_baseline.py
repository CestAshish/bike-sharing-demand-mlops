"""Baseline: predictions and ingestion_stats as delivered for Defense 1.

Written with IF NOT EXISTS so that a database created by the old
``create_all`` / DAG ``CREATE TABLE`` code converges with a fresh one.
JSON columns are converted to JSONB, which the monitoring views query.

Revision ID: 0001_baseline
Revises:
"""
from __future__ import annotations

from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

JSONB_COLUMNS = [
    ("predictions", "features"),
    ("ingestion_stats", "missing_columns"),
    ("ingestion_stats", "error_counts"),
]


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS predictions (
            id SERIAL PRIMARY KEY,
            prediction DOUBLE PRECISION NOT NULL,
            source VARCHAR(32) NOT NULL,
            model_name VARCHAR(128) NOT NULL,
            features JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_predictions_source "
        "ON predictions (source)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_predictions_created_at "
        "ON predictions (created_at)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ingestion_stats (
            id SERIAL PRIMARY KEY,
            file_name VARCHAR(255) NOT NULL,
            total_rows INTEGER NOT NULL,
            valid_rows INTEGER NOT NULL,
            invalid_rows INTEGER NOT NULL,
            invalid_percent DOUBLE PRECISION NOT NULL,
            criticality VARCHAR(32) NOT NULL,
            missing_columns JSONB NOT NULL,
            error_counts JSONB NOT NULL,
            gx_success BOOLEAN NOT NULL,
            gx_failed_expectations INTEGER NOT NULL,
            gx_report_path VARCHAR(1024),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    for column in ("file_name", "criticality", "created_at"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_ingestion_stats_{column} "
            f"ON ingestion_stats ({column})"
        )
    for table, column in JSONB_COLUMNS:
        op.execute(
            f"""
            DO $$
            BEGIN
                IF (
                    SELECT data_type FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = '{table}' AND column_name = '{column}'
                ) = 'json' THEN
                    ALTER TABLE {table}
                        ALTER COLUMN {column} TYPE JSONB USING {column}::jsonb;
                END IF;
            END $$;
            """
        )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ingestion_stats")
    op.execute("DROP TABLE IF EXISTS predictions")
