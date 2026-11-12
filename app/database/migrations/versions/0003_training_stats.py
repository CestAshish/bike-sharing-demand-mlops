"""Training runs, their feature statistics and their lifecycle.

The row with ``is_champion = true`` is the drift baseline; the partial unique
index guarantees there is at most one.

Revision ID: 0003_training_stats
Revises: 0002_model_version
"""
from __future__ import annotations

from alembic import op

revision = "0003_training_stats"
down_revision = "0002_model_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE training_stats (
            id SERIAL PRIMARY KEY,
            model_version VARCHAR(32) NOT NULL UNIQUE,
            run_id VARCHAR(64) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            train_rows INTEGER NOT NULL,
            new_rows INTEGER NOT NULL,
            statistics JSONB NOT NULL,
            trained_ids JSONB NOT NULL,
            input_files JSONB NOT NULL,
            candidate_rmse DOUBLE PRECISION,
            candidate_mae DOUBLE PRECISION,
            candidate_r2 DOUBLE PRECISION,
            champion_version VARCHAR(32),
            champion_rmse DOUBLE PRECISION,
            inference_ms DOUBLE PRECISION,
            evaluation_reason TEXT,
            lifecycle_status VARCHAR(16) NOT NULL DEFAULT 'pending'
                CHECK (lifecycle_status IN
                    ('pending', 'promoted', 'rejected')),
            is_champion BOOLEAN NOT NULL DEFAULT FALSE,
            promoted_at TIMESTAMPTZ
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX ux_training_stats_one_champion "
        "ON training_stats (is_champion) WHERE is_champion"
    )
    op.execute(
        "CREATE INDEX ix_training_stats_created_at "
        "ON training_stats (created_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS training_stats")
