from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from scripts import build_grafana
from scripts.next_version import next_version

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "app/database/migrations/versions"


@pytest.mark.parametrize(
    ("last", "labels", "expected"),
    [
        (None, [], "v1.0.0"),
        ("v1.0.0", [], "v1.1.0"),
        ("v1.1.0", ["patch"], "v1.1.1"),
        ("v1.4.2", ["Major", "docs"], "v2.0.0"),
    ],
)
def test_next_version(last, labels, expected):
    assert next_version(last, labels) == expected


def test_next_version_rejects_unknown_tag():
    with pytest.raises(ValueError):
        next_version("release-1")


def test_release_workflow_runs_on_main_and_creates_release():
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    assert 'branches: ["main"]' in workflow
    assert "contents: write" in workflow
    assert "gh release create" in workflow
    assert "--generate-notes" in workflow


def test_committed_grafana_files_match_generator():
    for name, board in (("data-quality", build_grafana.data_quality_dashboard),
                        ("drift", build_grafana.drift_dashboard)):
        path = ROOT / f"monitoring/grafana/dashboards/{name}.json"
        assert json.loads(path.read_text(encoding="utf-8")) == board()
    rules = build_grafana.RULES_PATH.read_text(encoding="utf-8")
    assert json.loads(rules.split("\n", 1)[1]) == build_grafana.alert_rules()


def test_each_dashboard_has_at_least_four_time_panels_with_thresholds():
    for board in (build_grafana.data_quality_dashboard(),
                  build_grafana.drift_dashboard()):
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


def test_dashboards_cover_the_five_error_categories():
    view = (MIGRATIONS / "0004_monitoring_views.py").read_text()
    for category in ("completeness", "validity", "consistency", "schema",
                     "type"):
        assert f"THEN '{category}'" in view


def test_two_alert_rules_per_dashboard_routed_by_team():
    groups = build_grafana.alert_rules()["groups"]
    teams = [rule["labels"]["team"] for g in groups for rule in g["rules"]]
    assert teams.count("data") >= 2 and teams.count("ml") >= 2
    policies = (
        ROOT / "monitoring/grafana/provisioning/alerting/policies.yaml"
    ).read_text()
    assert '["team", "=", "data"]' in policies
    assert '["team", "=", "ml"]' in policies


def test_every_dashboard_view_is_created_by_a_migration():
    sql = " ".join(
        query["rawSql"]
        for board in (build_grafana.data_quality_dashboard(),
                      build_grafana.drift_dashboard())
        for panel in board["panels"] for query in panel["targets"]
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


def test_teams_alerts_are_adaptive_cards_with_link_buttons():
    import yaml

    path = ROOT / "monitoring/grafana/provisioning/alerting/contact-points.yaml"
    points = yaml.safe_load(path.read_text(encoding="utf-8"))["contactPoints"]
    assert {p["name"] for p in points} == {"Data Quality Alerts", "ML Alerts"}
    for point in points:
        receiver = point["receivers"][0]
        assert receiver["type"] == "webhook"
        template = receiver["settings"]["payload"]["template"]
        assert "application/vnd.microsoft.card.adaptive" in template
        assert template.count('"Action.OpenUrl"') == 3  # rule, dashboard, silence
        assert ".SilenceURL" in template and ".GeneratorURL" in template
