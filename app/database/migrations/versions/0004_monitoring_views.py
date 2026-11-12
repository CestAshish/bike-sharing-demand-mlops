"""Views that power the two Grafana dashboards.

Grafana connects as ``grafana_reader``, which may only SELECT from these views
(see ``app/database/grafana_role.py``). Serving windows are 10 minutes, and
each prediction is compared with the training statistics of the model
version that produced it.

Revision ID: 0004_monitoring_views
Revises: 0003_training_stats
"""
from __future__ import annotations

from alembic import op

revision = "0004_monitoring_views"
down_revision = "0003_training_stats"
branch_labels = None
depends_on = None

WINDOW = "date_bin('10 minutes', f.time, TIMESTAMPTZ '2000-01-01 00:00:00+00')"

VIEWS = {
    "v_ingestion_files": """
        SELECT
            s.created_at AS time,
            s.id,
            s.file_name,
            s.total_rows,
            s.valid_rows,
            s.invalid_rows,
            s.invalid_percent,
            s.criticality,
            jsonb_array_length(s.missing_columns) > 0 AS schema_break,
            s.missing_columns,
            COALESCE(s.report_url, s.gx_report_path) AS report_url
        FROM ingestion_stats s
    """,
    "v_ingestion_errors": """
        SELECT
            s.created_at AS time,
            s.file_name,
            e.key AS error_type,
            CASE e.key
                WHEN 'null_required_value' THEN 'completeness'
                WHEN 'invalid_range' THEN 'validity'
                WHEN 'invalid_category' THEN 'consistency'
                WHEN 'duplicate_instant' THEN 'consistency'
                WHEN 'holiday_workingday_inconsistency' THEN 'consistency'
                WHEN 'missing_required_column' THEN 'schema'
                WHEN 'invalid_numeric_type' THEN 'type'
                ELSE 'other'
            END AS category,
            e.value::int AS error_count
        FROM ingestion_stats s
        CROSS JOIN LATERAL jsonb_each_text(s.error_counts) AS e(key, value)
    """,
    "v_prediction_features": """
        SELECT
            p.created_at AS time,
            p.id,
            p.source,
            COALESCE(p.model_version, 'unknown') AS model_version,
            p.prediction,
            (p.features ->> 'temp')::float AS temp,
            (p.features ->> 'hum')::float AS hum,
            (p.features ->> 'windspeed')::float AS windspeed,
            (p.features ->> 'weathersit')::int AS weathersit,
            (p.features ->> 'season')::int AS season,
            (p.features ->> 'hr')::int AS hr
        FROM predictions p
    """,
    "v_model_baseline": """
        SELECT
            t.model_version,
            t.is_champion,
            t.created_at,
            t.promoted_at,
            (t.statistics #>> '{numerical,temp,mean}')::float AS temp_mean,
            (t.statistics #>> '{numerical,temp,std}')::float AS temp_std,
            t.statistics #> '{numerical,temp,proportions}' AS temp_proportions,
            t.statistics #> '{categorical,weathersit}' AS weathersit_shares,
            (t.statistics #>> '{target,cnt,mean}')::float AS cnt_mean,
            (t.statistics #>> '{target,cnt,std}')::float AS cnt_std,
            (t.statistics #>> '{target,cnt,p99}')::float AS cnt_p99
        FROM training_stats t
        WHERE t.lifecycle_status = 'promoted'
    """,
    "v_temp_drift": f"""
        SELECT
            {WINDOW} AS time,
            f.model_version,
            count(*)::int AS n_predictions,
            avg(f.temp) AS serving_mean,
            stddev_samp(f.temp) AS serving_std,
            b.temp_mean AS baseline_mean,
            b.temp_mean + b.temp_std AS baseline_upper,
            b.temp_mean - b.temp_std AS baseline_lower,
            (avg(f.temp) - b.temp_mean) / NULLIF(b.temp_std, 0)
                AS mean_shift_sigma
        FROM v_prediction_features f
        JOIN v_model_baseline b USING (model_version)
        GROUP BY 1, 2, b.temp_mean, b.temp_std
    """,
    "v_temp_psi": f"""
        WITH serving AS (
            SELECT
                {WINDOW} AS time,
                f.model_version,
                LEAST(GREATEST(width_bucket(f.temp, 0, 1, 10), 1), 10)
                    AS bucket
            FROM v_prediction_features f
        ),
        counts AS (
            SELECT time, model_version, bucket, count(*)::float AS n
            FROM serving GROUP BY 1, 2, 3
        ),
        totals AS (
            SELECT time, model_version, sum(n) AS total
            FROM counts GROUP BY 1, 2
        ),
        expected AS (
            SELECT
                b.model_version,
                e.ordinality::int AS bucket,
                e.value::float AS share
            FROM v_model_baseline b
            CROSS JOIN LATERAL jsonb_array_elements_text(b.temp_proportions)
                WITH ORDINALITY AS e(value, ordinality)
        ),
        grid AS (
            SELECT
                t.time,
                t.model_version,
                t.total,
                GREATEST(x.share, 0.0001) AS expected,
                GREATEST(COALESCE(c.n, 0) / t.total, 0.0001) AS actual
            FROM totals t
            JOIN expected x USING (model_version)
            LEFT JOIN counts c
                ON c.time = t.time
               AND c.model_version = t.model_version
               AND c.bucket = x.bucket
        )
        SELECT
            time,
            model_version,
            max(total)::int AS n_predictions,
            sum((actual - expected) * ln(actual / expected)) AS psi
        FROM grid
        GROUP BY time, model_version
    """,
    "v_weathersit_drift": f"""
        WITH serving AS (
            SELECT {WINDOW} AS time, f.model_version, f.weathersit
            FROM v_prediction_features f
        ),
        totals AS (
            SELECT time, model_version, count(*)::float AS total
            FROM serving GROUP BY 1, 2
        ),
        counts AS (
            SELECT time, model_version, weathersit, count(*)::float AS n
            FROM serving GROUP BY 1, 2, 3
        ),
        expected AS (
            SELECT
                b.model_version,
                gs.category AS weathersit,
                COALESCE(
                    (b.weathersit_shares ->> gs.category::text)::float, 0
                ) AS baseline_share
            FROM v_model_baseline b
            CROSS JOIN generate_series(1, 4) AS gs(category)
        )
        SELECT
            t.time,
            t.model_version,
            x.weathersit,
            t.total::int AS n_predictions,
            COALESCE(c.n, 0) / t.total AS serving_share,
            x.baseline_share,
            abs(COALESCE(c.n, 0) / t.total - x.baseline_share) AS abs_diff
        FROM totals t
        JOIN expected x USING (model_version)
        LEFT JOIN counts c
            ON c.time = t.time
           AND c.model_version = t.model_version
           AND c.weathersit = x.weathersit
    """,
    "v_prediction_behaviour": f"""
        SELECT
            {WINDOW} AS time,
            f.model_version,
            count(*)::int AS n_predictions,
            avg(f.prediction) AS mean_prediction,
            stddev_samp(f.prediction) AS std_prediction,
            b.cnt_mean AS baseline_mean,
            b.cnt_std AS baseline_std,
            100 * (avg(f.prediction) - b.cnt_mean) / NULLIF(b.cnt_mean, 0)
                AS mean_shift_pct,
            100 * avg(
                CASE
                    WHEN f.prediction < 0 OR f.prediction > b.cnt_p99 * 1.5
                    THEN 1 ELSE 0
                END
            ) AS out_of_range_pct
        FROM v_prediction_features f
        JOIN v_model_baseline b USING (model_version)
        GROUP BY 1, 2, b.cnt_mean, b.cnt_std, b.cnt_p99
    """,
    "v_model_promotions": """
        SELECT
            COALESCE(t.promoted_at, t.created_at) AS time,
            t.model_version,
            t.candidate_rmse,
            t.champion_version,
            t.champion_rmse,
            t.evaluation_reason
        FROM training_stats t
        WHERE t.lifecycle_status = 'promoted'
    """,
    "v_training_runs": """
        SELECT
            t.created_at AS time,
            t.model_version,
            t.lifecycle_status,
            t.is_champion,
            t.train_rows,
            t.new_rows,
            t.candidate_rmse,
            t.champion_rmse,
            t.inference_ms,
            t.evaluation_reason
        FROM training_stats t
    """,
}


def upgrade() -> None:
    # Views reference earlier views, so dict order is creation order.
    for name, sql in VIEWS.items():
        op.execute(f"CREATE OR REPLACE VIEW {name} AS {sql}")


def downgrade() -> None:
    for name in reversed(list(VIEWS)):
        op.execute(f"DROP VIEW IF EXISTS {name}")
