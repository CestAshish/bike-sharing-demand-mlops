from __future__ import annotations

from pathlib import Path

import pandas as pd

from app.notifications import teams
from dags import ingestion_dag


def make_rows(count: int = 20) -> list[dict]:
    return [
        {
            "instant": index + 1,
            "dteday": "2012-01-01",
            "season": 1,
            "yr": 1,
            "mnth": 1,
            "hr": index % 24,
            "holiday": 0,
            "weekday": 1,
            "workingday": 1,
            "weathersit": 1,
            "temp": 0.5,
            "atemp": 0.5,
            "hum": 0.5,
            "windspeed": 0.2,
            "casual": 1,
            "registered": 2,
            "cnt": 3,
        }
        for index in range(count)
    ]


def test_ingestion_dag_metadata() -> None:
    assert ingestion_dag.DAG_ID == "bike_data_ingestion"
    assert ingestion_dag.MAX_ACTIVE_RUNS == 1
    assert ingestion_dag.TASK_IDS == [
        "read_data",
        "validate_data",
        "save_statistics",
        "send_alerts",
        "split_and_save_data",
    ]
    if ingestion_dag.ingestion_dag is not None:
        split_task = ingestion_dag.ingestion_dag.task_dict[
            "split_and_save_data"
        ]
        assert split_task.multiple_outputs is False


def test_read_data_returns_content_and_deletes_raw_file(tmp_path) -> None:
    raw_data_dir = tmp_path / "raw_data"
    raw_data_dir.mkdir()
    file_path = raw_data_dir / "batch_001.csv"
    pd.DataFrame(make_rows(10)).to_csv(file_path, index=False)

    result = ingestion_dag.read_random_raw_file(str(raw_data_dir))

    assert result["status"] == "read"
    assert result["file_name"] == "batch_001.csv"
    assert "instant,dteday,season" in result["csv_content"]
    assert not file_path.exists()


def test_read_data_skips_when_raw_folder_is_empty(tmp_path) -> None:
    raw_data_dir = tmp_path / "raw_data"
    raw_data_dir.mkdir()

    result = ingestion_dag.read_random_raw_file(str(raw_data_dir))

    assert result == {
        "status": "skipped",
        "reason": "No raw data files found",
    }


def test_validate_and_split_file(tmp_path) -> None:
    raw_data_dir = tmp_path / "raw_data"
    good_data_dir = tmp_path / "good_data"
    bad_data_dir = tmp_path / "bad_data"
    raw_data_dir.mkdir()
    file_path = raw_data_dir / "batch_001.csv"
    pd.DataFrame(make_rows(10)).to_csv(file_path, index=False)

    read_result = ingestion_dag.read_random_raw_file(str(raw_data_dir))
    validation_result = ingestion_dag.validate_file(read_result)
    outputs = ingestion_dag.split_valid_and_invalid_data(
        validation_result=validation_result,
        good_data_dir=str(good_data_dir),
        bad_data_dir=str(bad_data_dir),
    )

    assert validation_result["status"] == "validated"
    assert validation_result["summary"]["criticality"] == "none"
    assert Path(outputs["good_file"]).exists()
    assert outputs["bad_file"] is None
    assert not file_path.exists()


def test_missing_column_file_is_written_only_to_bad_data(tmp_path) -> None:
    raw_data_dir = tmp_path / "raw_data"
    good_data_dir = tmp_path / "good_data"
    bad_data_dir = tmp_path / "bad_data"
    raw_data_dir.mkdir()
    file_path = raw_data_dir / "missing_column.csv"
    rows = pd.DataFrame(make_rows(10)).drop(columns=["dteday"])
    rows.to_csv(file_path, index=False)

    read_result = ingestion_dag.read_random_raw_file(str(raw_data_dir))
    validation_result = ingestion_dag.validate_file(read_result)
    outputs = ingestion_dag.split_valid_and_invalid_data(
        validation_result,
        str(good_data_dir),
        str(bad_data_dir),
    )

    assert validation_result["summary"]["criticality"] == "high"
    assert validation_result["summary"]["valid_rows"] == 0
    assert validation_result["summary"]["invalid_rows"] == 10
    assert outputs["good_file"] is None
    assert Path(outputs["bad_file"]).exists()


def test_build_alert_message_for_high_criticality() -> None:
    validation_result = {
        "status": "validated",
        "summary": {
            "file_path": "batch_999.csv",
            "invalid_rows": 8,
            "invalid_percent": 80.0,
            "criticality": "high",
            "error_counts": {"invalid_range": 8},
            "gx_report_path": "data/gx/report.html",
        },
    }

    alert = ingestion_dag.build_alert_message(validation_result)

    assert alert["status"] == "alert_ready"
    assert alert["criticality"] == "high"
    assert "batch_999.csv" in alert["message"]
    assert "data/gx/report.html" in alert["message"]
    assert alert["report_path"] == "data/gx/report.html"
    assert "invalid range: 8" in alert["message"]


def test_alert_links_to_data_docs_server(monkeypatch) -> None:
    monkeypatch.setenv("DATA_DOCS_PUBLIC_URL", "http://127.0.0.1:8081")
    report = str(
        Path("data/gx/gx/uncommitted/data_docs/local_site/validations/r.html")
    )
    alert = ingestion_dag.build_alert_message({
        "status": "validated",
        "summary": {
            "file_path": "batch_1.csv", "invalid_rows": 10,
            "invalid_percent": 100.0, "criticality": "high",
            "error_counts": {"invalid_range": 10},
            "gx_report_path": report,
        },
    })
    expected = "http://127.0.0.1:8081/validations/r.html"
    assert alert["report_url"] == expected
    assert expected in alert["message"]


def test_teams_message_includes_error_breakdown(monkeypatch):
    from unittest.mock import Mock

    result = {
        "status": "validated",
        "summary": {
            "file_path": "mixed.csv", "invalid_rows": 3,
            "invalid_percent": 30, "criticality": "medium",
            "error_counts": {
                "null_required_value": 1, "invalid_category": 1,
                "invalid_numeric_type": 1, "invalid_range": 0,
            },
            "missing_columns": ["dteday"],
            "gx_report_path": "current.html",
        },
    }
    post = Mock()
    post.return_value.status_code = 202
    monkeypatch.setattr(teams.requests, "post", post)
    monkeypatch.setenv("TEAMS_WEBHOOK_URL", "https://example.test/webhook")
    ingestion_dag.send_alert(ingestion_dag.build_alert_message(result))
    card = post.call_args.kwargs["json"]["attachments"][0]["content"]
    message = card["body"][1]["text"]
    assert "null required value: 1" in message
    assert "invalid category: 1" in message
    assert "invalid numeric type: 1" in message
    assert "invalid range: 0" not in message
    assert "missing columns: dteday" in message
    assert "current.html" in message


def test_failed_validation_preserves_read_payload(tmp_path, monkeypatch):
    from unittest.mock import Mock
    import pytest

    read_result = {
        "status": "read", "file_name": "retry.csv",
        "file_path": str(tmp_path / "retry.csv"),
        "csv_content": "instant\n1\n",
    }
    monkeypatch.setattr(ingestion_dag, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(
        ingestion_dag, "validate_bike_data",
        Mock(side_effect=RuntimeError("Data Docs generation failed")),
    )
    with pytest.raises(RuntimeError, match="Data Docs generation failed"):
        ingestion_dag.validate_file(read_result)
    assert read_result["csv_content"] == "instant\n1\n"
    assert not (tmp_path / "data/processing_data/retry.csv").exists()


def test_send_alert_skips_when_webhook_is_missing(monkeypatch) -> None:
    monkeypatch.delenv("TEAMS_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    alert = {
        "status": "alert_ready",
        "criticality": "high",
        "message": "High data quality issue",
        "error_counts": {"invalid_range": 8},
    }

    delivery = ingestion_dag.send_alert(alert)

    assert delivery["delivery_status"] == "skipped"
    assert "webhook URL" in delivery["delivery_reason"]


def test_send_alert_posts_to_configured_webhook(monkeypatch) -> None:
    calls = []

    class DummyResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

    def fake_post(url, json, timeout):
        calls.append({"url": url, "json": json, "timeout": timeout})
        return DummyResponse()

    monkeypatch.setenv("TEAMS_WEBHOOK_URL", "https://example.test/webhook")
    monkeypatch.setattr(teams.requests, "post", fake_post)
    alert = {
        "status": "alert_ready",
        "criticality": "high",
        "message": "High data quality issue",
        "error_counts": {"invalid_range": 8},
    }

    delivery = ingestion_dag.send_alert(alert)

    assert delivery["delivery_status"] == "sent"
    assert delivery["status_code"] == 200
    assert len(calls) == 1
    assert calls[0]["url"] == "https://example.test/webhook"
    assert calls[0]["timeout"] == 10
    message = calls[0]["json"]
    assert message["type"] == "message"
    attachment = message["attachments"][0]
    assert attachment["contentType"] == (
        "application/vnd.microsoft.card.adaptive"
    )
    card = attachment["content"]
    assert card["type"] == "AdaptiveCard"
    assert card["body"][0]["text"] == "Bike Sharing Data Quality Alert"
    assert card["body"][1]["text"] == "High data quality issue"
    assert {"title": "Criticality", "value": "HIGH"} in card["body"][2][
        "facts"
    ]
    assert "actions" not in card


def test_teams_card_links_to_report(monkeypatch) -> None:
    from unittest.mock import Mock

    post = Mock()
    post.return_value.status_code = 202
    monkeypatch.setattr(teams.requests, "post", post)
    monkeypatch.setenv("TEAMS_WEBHOOK_URL", "https://example.test/webhook")
    ingestion_dag.send_alert({
        "status": "alert_ready",
        "criticality": "medium",
        "message": "Medium data quality issue",
        "error_counts": {},
        "report_url": "http://127.0.0.1:8081/validations/r.html",
    })
    card = post.call_args.kwargs["json"]["attachments"][0]["content"]
    assert card["actions"] == [{
        "type": "Action.OpenUrl",
        "title": "Open Data Docs report",
        "url": "http://127.0.0.1:8081/validations/r.html",
    }]


def test_save_statistics_can_use_postgres_hook(monkeypatch) -> None:
    calls = []

    class FakePostgresHook:
        def __init__(self, postgres_conn_id):
            calls.append(("conn_id", postgres_conn_id))

        def run(self, sql):
            calls.append(("run", "CREATE TABLE" in sql))

        def get_first(self, sql, parameters):
            calls.append(("insert", parameters))
            return (123, "high")

    monkeypatch.setattr(ingestion_dag, "PostgresHook", FakePostgresHook)
    summary = ingestion_dag.ValidationSummary(
        file_path="batch_999.csv",
        total_rows=10,
        valid_rows=2,
        invalid_rows=8,
        invalid_percent=80.0,
        criticality="high",
        missing_columns=["dteday"],
        error_counts={"invalid_range": 8},
        gx_success=False,
        gx_failed_expectations=2,
        gx_report_path="data/gx/report.html",
    )

    result = ingestion_dag.save_statistics_with_postgres_hook(
        summary,
        postgres_conn_id="dsp_postgres",
    )

    assert result == {
        "status": "saved",
        "stat_id": 123,
        "criticality": "high",
        "database_method": "postgres_hook",
        "postgres_conn_id": "dsp_postgres",
    }
    assert calls[0] == ("conn_id", "dsp_postgres")
    assert calls[1] == ("run", True)
    assert calls[2][0] == "insert"
