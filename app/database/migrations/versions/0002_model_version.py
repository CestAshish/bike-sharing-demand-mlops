"""Store the serving model version per prediction and a Data Docs URL per
ingestion, so dashboards can split behaviour before and after retraining and
link straight to the report.

Revision ID: 0002_model_version
Revises: 0001_baseline
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_model_version"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "predictions", sa.Column("model_version", sa.String(32), nullable=True)
    )
    op.create_index(
        "ix_predictions_model_version", "predictions", ["model_version"]
    )
    op.add_column(
        "ingestion_stats",
        sa.Column("report_url", sa.String(1024), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ingestion_stats", "report_url")
    op.drop_index("ix_predictions_model_version", table_name="predictions")
    op.drop_column("predictions", "model_version")
