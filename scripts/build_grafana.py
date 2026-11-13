"""Generate the Grafana dashboards and alert rules (monitoring as code).

Edit this file, then regenerate and commit the output:

    python -m scripts.build_grafana

Writes monitoring/grafana/dashboards/*.json and
monitoring/grafana/provisioning/alerting/rules.yaml. Every query reads a
``v_*`` view from migration 0004_monitoring_views.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_DIR = ROOT / "monitoring/grafana/dashboards"
RULES_PATH = ROOT / "monitoring/grafana/provisioning/alerting/rules.yaml"
DATASOURCE = {"type": "grafana-postgresql-datasource", "uid": "postgres-dsp"}
FOLDER = "Bike Sharing"

GREEN, YELLOW, ORANGE, RED = "green", "#EAB839", "orange", "red"


def steps(*pairs) -> dict:
    """steps((GREEN, None), (ORANGE, 10), (RED, 50)) -> Grafana thresholds."""
    return {
        "mode": "absolute",
        "steps": [{"color": color, "value": value} for color, value in pairs],
    }


def target(sql: str, fmt: str = "time_series", ref: str = "A") -> dict:
    return {
        "refId": ref,
        "datasource": DATASOURCE,
        "editorMode": "code",
        "format": fmt,
        "rawQuery": True,
        "rawSql": " ".join(sql.split()),
    }


def color_override(series: str, color: str) -> dict:
    return {
        "matcher": {"id": "byName", "options": series},
        "properties": [
            {"id": "color", "value": {"mode": "fixed", "fixedColor": color}}
        ],
    }


def timeseries(
    title, description, sql, grid, thresholds, unit="short",
    bars=False, stacked=False, colour_by_threshold=True, overrides=(),
    minimum=None, maximum=None, show_thresholds=True,
) -> dict:
    custom = {
        "drawStyle": "bars" if bars else "line",
        "lineWidth": 2,
        "fillOpacity": 80 if bars else 10,
        "showPoints": "never" if bars else "always",
        "pointSize": 6,
        "spanNulls": False,
        "barAlignment": -1,
        "stacking": {"mode": "normal" if stacked else "none", "group": "A"},
        "thresholdsStyle": {
            "mode": "line+area" if show_thresholds else "off"
        },
        "gradientMode": "scheme" if colour_by_threshold else "none",
    }
    defaults = {
        "unit": unit,
        "custom": custom,
        "thresholds": thresholds,
        "color": {
            "mode": "thresholds" if colour_by_threshold else "palette-classic"
        },
    }
    if minimum is not None:
        defaults["min"] = minimum
    if maximum is not None:
        defaults["max"] = maximum
    return {
        "type": "timeseries",
        "title": title,
        "description": description,
        "datasource": DATASOURCE,
        "gridPos": grid,
        "targets": [target(sql)],
        "fieldConfig": {"defaults": defaults, "overrides": list(overrides)},
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom",
                       "showLegend": True},
            "tooltip": {"mode": "multi", "sort": "none"},
        },
    }


def grid(x, y, w=12, h=8) -> dict:
    return {"x": x, "y": y, "w": w, "h": h}


def dashboard(uid, title, description, panels, annotations=()) -> dict:
    for number, panel in enumerate(panels, start=1):
        panel["id"] = number
    return {
        "uid": uid,
        "title": title,
        "description": description,
        "tags": ["bike-sharing"],
        "timezone": "browser",
        "editable": False,
        "refresh": "30s",
        "time": {"from": "now-3h", "to": "now"},
        "schemaVersion": 41,
        "version": 1,
        "panels": panels,
        "annotations": {"list": [
            {
                "builtIn": 1,
                "datasource": {"type": "grafana", "uid": "-- Grafana --"},
                "enable": True, "hide": True, "name": "Annotations & Alerts",
                "iconColor": "rgba(0, 211, 255, 1)", "type": "dashboard",
            },
            *annotations,
        ]},
        "templating": {"list": []},
    }


CRITICALITY_COLOURS = {"none": GREEN, "low": YELLOW, "medium": ORANGE,
                       "high": RED}


def data_quality_dashboard() -> dict:
    files = timeseries(
        "Invalid rows per ingested file (%)",
        "One point per ingested file. Green below 10% (none/low), orange "
        "10-50% (medium), red above 50% (high) - the same cut-offs as the "
        "criticality rules.",
        """SELECT time, invalid_percent AS "invalid %"
           FROM v_ingestion_files WHERE $__timeFilter(time) ORDER BY time""",
        grid(0, 0), steps((GREEN, None), (ORANGE, 10), (RED, 50.01)),
        unit="percent", minimum=0, maximum=100,
    )
    files["fieldConfig"]["defaults"]["custom"]["lineWidth"] = 1
    categories = timeseries(
        "Errors by category (5 min)",
        "Invalid values per validation category: completeness (nulls), "
        "validity (ranges), consistency (categories, duplicates, "
        "holiday/workingday), schema (missing columns), type (non-numeric).",
        """SELECT $__timeGroupAlias(time, '5m'), category AS metric,
                  sum(error_count) AS value
           FROM v_ingestion_errors
           WHERE $__timeFilter(time) AND category <> 'other'
           GROUP BY 1, 2 ORDER BY 1""",
        grid(12, 0), steps((GREEN, None)), bars=True, stacked=True,
        colour_by_threshold=False, show_thresholds=False,
        overrides=[
            color_override("completeness", "purple"),
            color_override("validity", "orange"),
            color_override("consistency", "blue"),
            color_override("schema", "red"),
            color_override("type", "yellow"),
        ],
    )
    criticality = timeseries(
        "Files by criticality (15 min)",
        "How many ingested files fell into each criticality level. A growing "
        "red share means incoming data is getting worse.",
        """SELECT $__timeGroupAlias(time, '15m'), criticality AS metric,
                  count(*) AS value
           FROM v_ingestion_files WHERE $__timeFilter(time)
           GROUP BY 1, 2 ORDER BY 1""",
        grid(0, 8), steps((GREEN, None)), bars=True, stacked=True,
        colour_by_threshold=False, show_thresholds=False,
        overrides=[color_override(name, colour)
                   for name, colour in CRITICALITY_COLOURS.items()],
    )
    share = timeseries(
        "Invalid share of ingested rows (10 min)",
        "Invalid rows / all rows ingested in each 10-minute window. Orange "
        "above 10%, red above 30% (alert A2 fires above 30% over 15 min).",
        """SELECT $__timeGroupAlias(time, '10m'),
                  100.0 * sum(invalid_rows) / NULLIF(sum(total_rows), 0)
                      AS "invalid rows %"
           FROM v_ingestion_files WHERE $__timeFilter(time)
           GROUP BY 1 ORDER BY 1""",
        grid(12, 8), steps((GREEN, None), (ORANGE, 10), (RED, 30)),
        unit="percent", minimum=0, maximum=100,
    )
    schema = {
        "type": "state-timeline",
        "title": "Schema breaks (missing required columns)",
        "description": "Red when at least one file in the 5-minute window "
                       "was missing a required column (schema category).",
        "datasource": DATASOURCE,
        "gridPos": grid(0, 16, 24, 5),
        "targets": [target(
            """SELECT $__timeGroupAlias(time, '5m'),
                      max(CASE WHEN schema_break THEN 1 ELSE 0 END)
                          AS "schema"
               FROM v_ingestion_files WHERE $__timeFilter(time)
               GROUP BY 1 ORDER BY 1"""
        )],
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "thresholds"},
                "thresholds": steps((GREEN, None), (RED, 1)),
                "mappings": [{"type": "value", "options": {
                    "0": {"text": "OK", "color": GREEN, "index": 0},
                    "1": {"text": "missing column", "color": RED,
                          "index": 1},
                }}],
                "custom": {"fillOpacity": 80, "lineWidth": 0},
            },
            "overrides": [],
        },
        "options": {"showValue": "never", "mergeValues": True,
                    "rowHeight": 0.8, "legend": {"showLegend": False}},
    }
    table = {
        "type": "table",
        "title": "Latest medium and high criticality files",
        "description": "Click a report to open its Great Expectations Data "
                       "Docs page (served by nginx).",
        "datasource": DATASOURCE,
        "gridPos": grid(0, 21, 24, 9),
        "targets": [target(
            """SELECT time, file_name, criticality,
                      invalid_rows, total_rows, invalid_percent,
                      report_url AS report
               FROM v_ingestion_files
               WHERE $__timeFilter(time) AND criticality IN ('medium','high')
               ORDER BY time DESC LIMIT 25""", fmt="table",
        )],
        "fieldConfig": {
            "defaults": {"custom": {"align": "auto"}},
            "overrides": [
                {
                    "matcher": {"id": "byName", "options": "criticality"},
                    "properties": [
                        {"id": "custom.cellOptions",
                         "value": {"type": "color-background"}},
                        {"id": "mappings", "value": [{
                            "type": "value",
                            "options": {
                                name: {"color": colour, "index": index}
                                for index, (name, colour) in enumerate(
                                    CRITICALITY_COLOURS.items())
                            },
                        }]},
                    ],
                },
                {
                    "matcher": {"id": "byName", "options": "report"},
                    "properties": [{"id": "links", "value": [{
                        "title": "Open Data Docs report",
                        "url": "${__value.raw}",
                        "targetBlank": True,
                    }]}],
                },
                {
                    "matcher": {"id": "byName", "options": "invalid_percent"},
                    "properties": [{"id": "unit", "value": "percent"}],
                },
            ],
        },
        "options": {"showHeader": True, "cellHeight": "sm"},
    }
    return dashboard(
        "bike-data-quality",
        "Bike Sharing - Ingested data quality",
        "For the data operations team: quality of files ingested by the "
        "bike_data_ingestion DAG, from the ingestion_stats table.",
        [files, categories, criticality, share, schema, table],
    )


def drift_dashboard() -> dict:
    promotions = {
        "name": "Model promotions",
        "datasource": DATASOURCE,
        "enable": True,
        "iconColor": "purple",
        "target": target(
            """SELECT time, 'Promoted v' || model_version || ' (RMSE '
                      || round(candidate_rmse::numeric, 1) || ' vs '
                      || COALESCE(round(champion_rmse::numeric, 1)::text,
                                  'none') || ')' AS text,
                      'promotion' AS tags
               FROM v_model_promotions WHERE $__timeFilter(time)""",
            fmt="table",
        ),
    }
    temp_lines = timeseries(
        "temp: serving mean vs training baseline (10 min)",
        "Mean normalised temperature of prediction requests per 10-minute "
        "window, against the mean and +/-1 std of the data the serving "
        "model was trained on (its training_stats row).",
        """SELECT time, serving_mean AS "serving mean",
                  baseline_mean AS "training mean",
                  baseline_upper AS "training +1 std",
                  baseline_lower AS "training -1 std"
           FROM v_temp_drift WHERE $__timeFilter(time) ORDER BY time""",
        grid(0, 0), steps((GREEN, None)), colour_by_threshold=False,
        show_thresholds=False, minimum=0, maximum=1,
        overrides=[
            color_override("serving mean", "blue"),
            color_override("training mean", "green"),
            {**color_override("training +1 std", "#8AB8FF"), "properties": [
                {"id": "color",
                 "value": {"mode": "fixed", "fixedColor": "#8AB8FF"}},
                {"id": "custom.lineStyle",
                 "value": {"fill": "dash", "dash": [10, 10]}},
            ]},
            {**color_override("training -1 std", "#8AB8FF"), "properties": [
                {"id": "color",
                 "value": {"mode": "fixed", "fixedColor": "#8AB8FF"}},
                {"id": "custom.lineStyle",
                 "value": {"fill": "dash", "dash": [10, 10]}},
            ]},
        ],
    )
    temp_shift = timeseries(
        "temp: mean shift from training (std units)",
        "(serving mean - training mean) / training std. Green within 1 std, "
        "orange 1-2, red beyond 2 in either direction.",
        """SELECT time, mean_shift_sigma AS "shift (std)"
           FROM v_temp_drift WHERE $__timeFilter(time) ORDER BY time""",
        grid(12, 0),
        steps((RED, None), (ORANGE, -2), (GREEN, -1), (ORANGE, 1), (RED, 2)),
    )
    psi = timeseries(
        "temp: population stability index (10 min)",
        "PSI of the serving temp histogram against the training histogram "
        "(10 fixed bins on 0-1). Below 0.1 stable, 0.1-0.25 moderate, above "
        "0.25 significant drift (alert M1).",
        """SELECT time, psi AS "temp PSI" FROM v_temp_psi
           WHERE $__timeFilter(time) ORDER BY time""",
        grid(0, 8), steps((GREEN, None), (ORANGE, 0.1), (RED, 0.25)),
        minimum=0,
    )
    weather_mix = timeseries(
        "weathersit: serving share per category (10 min)",
        "Share of prediction requests per weather situation (1 clear, 2 "
        "mist, 3 light rain/snow, 4 heavy rain).",
        """SELECT time, 'weather ' || weathersit AS metric,
                  100 * serving_share AS value
           FROM v_weathersit_drift WHERE $__timeFilter(time)
           ORDER BY time""",
        grid(12, 8), steps((GREEN, None)), unit="percent", bars=True,
        stacked=True, colour_by_threshold=False, show_thresholds=False,
        minimum=0, maximum=100,
        overrides=[
            color_override("weather 1", "#FADE2A"),
            color_override("weather 2", "#8AB8FF"),
            color_override("weather 3", "#3274D9"),
            color_override("weather 4", "#1F3A93"),
        ],
    )
    weather_drift = timeseries(
        "weathersit: largest share difference vs training",
        "Largest absolute difference between a category's serving share and "
        "its training share. Orange above 0.1, red above 0.2.",
        """SELECT time, max(abs_diff) AS "max share difference"
           FROM v_weathersit_drift WHERE $__timeFilter(time)
           GROUP BY time ORDER BY time""",
        grid(0, 16), steps((GREEN, None), (ORANGE, 0.1), (RED, 0.2)),
        unit="percentunit", minimum=0,
    )
    prediction_mean = timeseries(
        "Predicted demand: mean shift vs training target (%)",
        "(mean prediction - mean cnt the model was trained on) / training "
        "mean. Within 30% green, 30-60% orange, beyond 60% red (alert M3).",
        """SELECT time, mean_shift_pct AS "mean shift %"
           FROM v_prediction_behaviour WHERE $__timeFilter(time)
           ORDER BY time""",
        grid(12, 16),
        steps((RED, None), (ORANGE, -60), (GREEN, -30), (ORANGE, 30),
              (RED, 60)),
        unit="percent",
    )
    prediction_levels = timeseries(
        "Predicted demand: mean vs training mean (10 min)",
        "Mean predicted rentals per hour per window, against the training "
        "target mean.",
        """SELECT time, mean_prediction AS "mean prediction",
                  baseline_mean AS "training cnt mean"
           FROM v_prediction_behaviour WHERE $__timeFilter(time)
           ORDER BY time""",
        grid(0, 24), steps((GREEN, None)), colour_by_threshold=False,
        show_thresholds=False, minimum=0,
        overrides=[color_override("mean prediction", "blue"),
                   color_override("training cnt mean", "green")],
    )
    prediction_spread = timeseries(
        "Predicted demand: standard deviation (10 min)",
        "Spread of predictions per window. Red below 5 means the model is "
        "close to a constant output (alert M2).",
        """SELECT time, std_prediction AS "prediction std"
           FROM v_prediction_behaviour WHERE $__timeFilter(time)
           ORDER BY time""",
        grid(12, 24), steps((RED, None), (ORANGE, 5), (GREEN, 20)),
        minimum=0,
    )
    out_of_range = timeseries(
        "Predicted demand: implausible values (%)",
        "Share of predictions below 0 or above 1.5 x the 99th percentile of "
        "training cnt. Orange above 1%, red above 5%.",
        """SELECT time, out_of_range_pct AS "out of range %"
           FROM v_prediction_behaviour WHERE $__timeFilter(time)
           ORDER BY time""",
        grid(0, 32), steps((GREEN, None), (ORANGE, 1), (RED, 5)),
        unit="percent", minimum=0,
    )
    runs = {
        "type": "table",
        "title": "Training runs",
        "description": "Every candidate from the training DAG, its test-set "
                       "RMSE against the champion's, and the decision.",
        "datasource": DATASOURCE,
        "gridPos": grid(12, 32),
        "targets": [target(
            """SELECT time, model_version AS version, lifecycle_status AS
                      status, is_champion AS champion, train_rows, new_rows,
                      round(candidate_rmse::numeric, 2) AS candidate_rmse,
                      round(champion_rmse::numeric, 2) AS champion_rmse,
                      round(inference_ms::numeric, 1) AS inference_ms
               FROM v_training_runs WHERE $__timeFilter(time)
               ORDER BY time DESC LIMIT 20""", fmt="table",
        )],
        "fieldConfig": {"defaults": {}, "overrides": [{
            "matcher": {"id": "byName", "options": "status"},
            "properties": [
                {"id": "custom.cellOptions",
                 "value": {"type": "color-background"}},
                {"id": "mappings", "value": [{"type": "value", "options": {
                    "promoted": {"color": GREEN, "index": 0},
                    "rejected": {"color": RED, "index": 1},
                    "pending": {"color": YELLOW, "index": 2},
                }}]},
            ],
        }]},
        "options": {"showHeader": True, "cellHeight": "sm"},
    }
    return dashboard(
        "bike-drift",
        "Bike Sharing - Data drift and predictions",
        "For ML engineers: serving features and predictions (predictions "
        "table) against the training statistics of the model version that "
        "made them (training_stats). Purple marks are promotions.",
        [temp_lines, temp_shift, psi, weather_mix, weather_drift,
         prediction_mean, prediction_levels, prediction_spread,
         out_of_range, runs],
        annotations=[promotions],
    )


def rule(uid, title, team, sql, operator, value, summary, window=600,
         pending="0s") -> dict:
    expression = {"type": "__expr__", "uid": "__expr__"}
    return {
        "uid": uid,
        "title": title,
        "condition": "C",
        "data": [
            {"refId": "A", "relativeTimeRange": {"from": window, "to": 0},
             "datasourceUid": DATASOURCE["uid"],
             "model": {**target(sql), "intervalMs": 60000,
                       "maxDataPoints": 43200}},
            {"refId": "B", "datasourceUid": "__expr__",
             "model": {"refId": "B", "type": "reduce", "expression": "A",
                       "reducer": "last", "settings": {"mode": "dropNN"},
                       "datasource": expression}},
            {"refId": "C", "datasourceUid": "__expr__",
             "model": {"refId": "C", "type": "threshold", "expression": "B",
                       "conditions": [{"evaluator": {
                           "type": operator, "params": [value]}}],
                       "datasource": expression}},
        ],
        "noDataState": "OK",
        "execErrState": "Error",
        "for": pending,
        "labels": {"team": team},
        "annotations": {"summary": summary},
        "isPaused": False,
    }


def alert_rules() -> dict:
    data_rules = [
        rule(
            "dq-high-criticality", "High criticality ingestion", "data",
            """SELECT now() AS time, count(*)::float AS value
               FROM v_ingestion_files
               WHERE criticality = 'high'
                 AND time > now() - interval '5 minutes'""",
            "gt", 0,
            "At least one file in the last 5 minutes was high criticality "
            "(missing column or more than 50% invalid rows). Check the "
            "Data quality dashboard and its Data Docs report.",
        ),
        rule(
            "dq-invalid-share", "Ingested data quality degrading", "data",
            """SELECT now() AS time,
                      100.0 * sum(invalid_rows) / NULLIF(sum(total_rows), 0)
                          AS value
               FROM v_ingestion_files
               WHERE time > now() - interval '15 minutes'""",
            "gt", 30,
            "More than 30% of rows ingested in the last 15 minutes were "
            "invalid.",
        ),
    ]
    ml_rules = [
        rule(
            "ml-temp-drift", "Significant temp drift (PSI)", "ml",
            """SELECT now() AS time, min(psi) AS value FROM (
                   SELECT psi FROM v_temp_psi
                   WHERE time > now() - interval '30 minutes'
                     AND n_predictions >= 20
                   ORDER BY time DESC LIMIT 2) recent
               HAVING count(*) = 2""",
            "gt", 0.25,
            "temp PSI has been above 0.25 for the last two 10-minute "
            "windows: serving temperatures no longer look like the "
            "training data.",
            window=1800,
        ),
        rule(
            "ml-constant-predictions", "Model predictions nearly constant",
            "ml",
            """SELECT now() AS time, stddev_samp(prediction) AS value
               FROM v_prediction_features
               WHERE time > now() - interval '30 minutes'
               HAVING count(*) >= 20""",
            "lt", 5,
            "The standard deviation of predictions over the last 30 minutes "
            "is below 5 rentals: the model is close to a constant output.",
            window=1800,
        ),
        rule(
            "ml-prediction-shift", "Predicted demand far from training",
            "ml",
            """SELECT now() AS time, value FROM (
                   SELECT abs(mean_shift_pct) AS value
                   FROM v_prediction_behaviour
                   WHERE time > now() - interval '20 minutes'
                     AND n_predictions >= 20
                   ORDER BY time DESC LIMIT 1) latest""",
            "gt", 60,
            "Mean predicted demand in the latest window is more than 60% "
            "away from the mean of the training target.",
            window=1200,
        ),
    ]
    return {
        "apiVersion": 1,
        "groups": [
            {"orgId": 1, "name": "data-quality", "folder": FOLDER,
             "interval": "1m", "rules": data_rules},
            {"orgId": 1, "name": "model-monitoring", "folder": FOLDER,
             "interval": "1m", "rules": ml_rules},
        ],
    }


def main() -> None:
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    for name, board in (("data-quality", data_quality_dashboard()),
                        ("drift", drift_dashboard())):
        path = DASHBOARD_DIR / f"{name}.json"
        path.write_text(json.dumps(board, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
        print(f"Wrote {path} ({len(board['panels'])} panels)")
    # JSON is valid YAML, and keeps this script free of a YAML dependency.
    RULES_PATH.write_text(
        "# Generated by scripts/build_grafana.py - do not edit by hand.\n"
        + json.dumps(alert_rules(), indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    print(f"Wrote {RULES_PATH}")


if __name__ == "__main__":
    main()
