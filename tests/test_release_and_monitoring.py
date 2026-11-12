from __future__ import annotations

import json
import re
from pathlib import Path

from scripts import build_grafana

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "app/database/migrations/versions"


def test_committed_drift_files_match_generator():
    path = ROOT / "monitoring/grafana/dashboards/drift.json"
    assert json.loads(path.read_text(encoding="utf-8")) == (
        build_grafana.drift_dashboard()
    )
    rules = build_grafana.RULES_PATH.read_text(encoding="utf-8")
    assert json.loads(rules.split("\n", 1)[1]) == build_grafana.alert_rules()


def test_drift_dashboard_has_four_time_panels_with_thresholds():
    board = build_grafana.drift_dashboard()
    timed = [p for p in board["panels"] if p["type"] == "timeseries"]
    assert len(timed) >= 4
    coloured = [
        p for p in board["panels"]
        if len(p["fieldConfig"]["defaults"].get("thresholds", {})
               .get("steps", [])) > 1
    ]
    assert len(coloured) >= 3
    for panel in board["panels"]:
        for query in panel["targets"]:
            assert "$__timeFilter(time)" in query["rawSql"]


def test_at_least_two_ml_alert_rules():
    groups = build_grafana.alert_rules()["groups"]
    teams = [rule["labels"]["team"] for g in groups for rule in g["rules"]]
    assert teams.count("ml") >= 2


def test_every_drift_view_is_created_by_a_migration():
    sql = " ".join(
        query["rawSql"]
        for panel in build_grafana.drift_dashboard()["panels"]
        for query in panel["targets"]
    )
    used = set(re.findall(r"\bv_[a-z_]+", sql))
    view_source = (MIGRATIONS / "0004_monitoring_views.py").read_text()
    for view in used:
        assert f'"{view}":' in view_source


def test_migrations_form_a_single_chain():
    revisions = {}
    for path in sorted(MIGRATIONS.glob("0*.py")):
        text = path.read_text()
        revision = re.search(r'^revision = "(.+)"', text, re.M).group(1)
        down = re.search(r"^down_revision = (.+)$", text, re.M).group(1)
        revisions[revision] = down.strip('"')
    assert list(revisions) == [
        "0001_baseline", "0002_model_version", "0003_training_stats",
        "0004_monitoring_views",
    ]
    assert revisions["0001_baseline"] == "None"
    for (_, down), previous in zip(list(revisions.items())[1:], revisions):
        assert down == previous
