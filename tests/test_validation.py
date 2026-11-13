from __future__ import annotations

import json
from pathlib import Path
import os

import pandas as pd
import pytest

from app.validation import bike_data
from app.validation.bike_data import validate_bike_data


def make_valid_rows(count: int = 10) -> list[dict]:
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
            "cnt": 100,
        }
        for index in range(count)
    ]


def test_validate_bike_data_marks_clean_file_as_valid(tmp_path) -> None:
    file_path = tmp_path / "clean.csv"
    pd.DataFrame(make_valid_rows()).to_csv(file_path, index=False)

    summary, good_df, bad_df = validate_bike_data(file_path)

    assert summary.criticality == "none"
    assert summary.invalid_rows == 0
    assert summary.valid_rows == 10
    assert summary.gx_success is True
    assert summary.gx_report_path is not None
    assert Path(summary.gx_report_path).exists()
    assert len(good_df) == 10
    assert bad_df.empty


def test_validate_bike_data_detects_corrupted_rows_and_missing_column(
    tmp_path,
) -> None:
    rows = make_valid_rows()
    rows[0]["hum"] = 2.5
    rows[1]["weathersit"] = 99
    rows[2]["windspeed"] = "not_a_number"
    rows[3]["holiday"] = 1
    rows[3]["workingday"] = 1
    rows[4]["instant"] = rows[5]["instant"]
    rows[6]["atemp"] = None
    file_path = tmp_path / "bad.csv"
    pd.DataFrame(rows).drop(columns=["dteday"]).to_csv(file_path, index=False)

    summary, good_df, bad_df = validate_bike_data(file_path)

    assert summary.criticality == "high"
    assert "dteday" in summary.missing_columns
    assert summary.invalid_rows == 10
    assert summary.valid_rows == 0
    assert summary.error_counts["missing_required_column"] == 10
    assert summary.gx_success is False
    assert good_df.empty
    assert len(bad_df) == 10


def test_data_docs_report_belongs_to_current_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    clean = tmp_path / "clean.csv"
    bad = tmp_path / "bad.csv"
    pd.DataFrame(make_valid_rows()).to_csv(clean, index=False)
    rows = make_valid_rows()
    rows[0]["hum"] = 2.5
    pd.DataFrame(rows).to_csv(bad, index=False)

    clean_summary, _, _ = validate_bike_data(clean)
    bad_summary, _, _ = validate_bike_data(bad)

    assert clean_summary.gx_success is True
    assert bad_summary.gx_success is False
    assert clean_summary.gx_report_path is not None
    assert bad_summary.gx_report_path is not None
    clean_report = Path(clean_summary.gx_report_path)
    bad_report = Path(bad_summary.gx_report_path)
    assert clean_report != bad_report
    assert clean_report.exists() and bad_report.exists()

    # An old page may be rewritten later or have a future timestamp. It must
    # never take precedence over the identifier of the new checkpoint run.
    os.utime(clean_report, (4102444800, 4102444800))
    next_summary, _, _ = validate_bike_data(bad)
    assert next_summary.gx_report_path not in {
        str(clean_report), str(bad_report),
    }
    assert Path(next_summary.gx_report_path).exists()


@pytest.mark.parametrize("column", list(bike_data.CATEGORY_RULES))
def test_fractional_categories_are_invalid(column):
    frame = pd.DataFrame(make_valid_rows())
    frame[column] = frame[column].astype(float)
    frame.loc[0, column] = min(bike_data.CATEGORY_RULES[column]) + 0.5
    invalid, counts = bike_data.collect_invalid_row_indices(frame)
    assert invalid == {0}
    assert counts["invalid_category"] == 1
    assert counts["invalid_numeric_type"] == 1


def test_fractional_category_is_rejected_by_gx_and_row_validation(
    tmp_path, monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    frame = pd.DataFrame(make_valid_rows())
    frame["weathersit"] = frame["weathersit"].astype(float)
    frame.loc[0, "weathersit"] = 1.5
    source = tmp_path / "fractional.csv"
    frame.to_csv(source, index=False)
    summary, good, bad = validate_bike_data(source)
    assert summary.gx_success is False
    assert len(good) == 9 and len(bad) == 1
    assert summary.error_counts["invalid_category"] == 1
    assert Path(summary.gx_report_path).exists()


def test_fractional_identifier_is_invalid():
    frame = pd.DataFrame(make_valid_rows())
    frame["instant"] = frame["instant"].astype(float)
    frame.loc[0, "instant"] = 1.5
    invalid, counts = bike_data.collect_invalid_row_indices(frame)
    assert invalid == {0}
    assert counts["invalid_numeric_type"] == 1


def test_checkpoint_failure_is_visible(tmp_path, monkeypatch):
    source = tmp_path / "clean.csv"
    pd.DataFrame(make_valid_rows()).to_csv(source, index=False)

    def fail_checkpoint(path):
        raise OSError("Report storage unavailable")

    monkeypatch.setattr(bike_data, "run_gx_checkpoint", fail_checkpoint)
    with pytest.raises(
        RuntimeError, match="Data Docs generation failed",
    ) as exc:
        validate_bike_data(source)
    assert isinstance(exc.value.__cause__, OSError)


def test_missing_data_docs_report_is_not_success(tmp_path, monkeypatch):
    source = tmp_path / "clean.csv"
    pd.DataFrame(make_valid_rows()).to_csv(source, index=False)
    monkeypatch.setattr(
        bike_data, "run_gx_checkpoint", lambda path: (True, 0, None),
    )
    with pytest.raises(RuntimeError, match="no Data Docs report"):
        validate_bike_data(source)


def test_site_url_to_path_keeps_windows_drive() -> None:
    url = r"file://C:\work\gx\uncommitted/data_docs/local_site/index.html"
    assert bike_data.site_url_to_path(url).startswith("C:")


def test_site_url_to_path_handles_posix_file_uri() -> None:
    path = "/opt/airflow/data/gx/gx/uncommitted/data_docs/local_site/a.html"
    assert bike_data.site_url_to_path("file://" + path) == str(Path(path))


def test_data_docs_report_url_maps_to_nginx_site() -> None:
    report = str(
        Path("/opt/airflow/data/gx/gx/uncommitted/data_docs/local_site")
        / "validations" / "suite" / "__none__" / "20260101T000000Z"
        / "bike_sharing_files-ingested_file.html"
    )
    url = bike_data.data_docs_report_url(report, "http://127.0.0.1:8081/")
    assert url == (
        "http://127.0.0.1:8081/validations/suite/__none__/20260101T000000Z/"
        "bike_sharing_files-ingested_file.html"
    )


def test_data_docs_report_url_outside_site_is_none() -> None:
    assert bike_data.data_docs_report_url("report.html", "http://x") is None
    assert bike_data.data_docs_report_url(None, "http://x") is None


def test_missing_label_column_is_high_criticality() -> None:
    frame = pd.DataFrame(make_valid_rows()).drop(columns=["cnt"])
    missing = [
        column for column in bike_data.REQUIRED_COLUMNS
        if column not in frame
    ]
    invalid, counts = bike_data.collect_invalid_row_indices(frame, missing)
    assert missing == ["cnt"]
    assert len(invalid) == 10
    assert bike_data.determine_criticality(missing, 100.0) == "high"


def test_negative_fractional_and_impossible_labels_are_invalid() -> None:
    rows = make_valid_rows()
    rows[0]["cnt"] = -1
    rows[1]["cnt"] = 12.5
    rows[2]["cnt"] = 5000
    invalid, counts = bike_data.collect_invalid_row_indices(
        pd.DataFrame(rows)
    )
    assert invalid == {0, 1, 2}
    assert counts["invalid_range"] == 2
    assert counts["invalid_numeric_type"] == 1


def test_committed_suite_matches_validation_rules() -> None:
    from scripts.build_expectation_suite import suite_document

    committed = json.loads(bike_data.SUITE_PATH.read_text(encoding="utf-8"))
    assert committed == suite_document()


def test_runtime_suite_is_loaded_from_artifact() -> None:
    suite = bike_data.load_expectation_suite()
    assert suite.name == bike_data.SUITE_NAME
    assert len(suite.expectations) == len(
        bike_data.build_expectation_suite().expectations
    )
