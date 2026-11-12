from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import pandas as pd
import great_expectations as gx
from great_expectations import (
    Checkpoint,
    ExpectationSuite,
    ValidationDefinition,
)
from great_expectations.expectations import (
    ExpectColumnToExist,
    ExpectColumnValuesToBeBetween,
    ExpectColumnValuesToBeInSet,
    ExpectColumnValuesToBeUnique,
    ExpectColumnValuesToNotBeNull,
)


REQUIRED_COLUMNS = [
    "instant",
    "dteday",
    "season",
    "yr",
    "mnth",
    "hr",
    "holiday",
    "weekday",
    "workingday",
    "weathersit",
    "temp",
    "atemp",
    "hum",
    "windspeed",
    "cnt",
]

NUMERIC_COLUMNS = [
    "instant",
    "season",
    "yr",
    "mnth",
    "hr",
    "holiday",
    "weekday",
    "workingday",
    "weathersit",
    "temp",
    "atemp",
    "hum",
    "windspeed",
    "cnt",
]

RANGE_RULES = {
    "season": (1, 4),
    "yr": (0, 1),
    "mnth": (1, 12),
    "hr": (0, 23),
    "holiday": (0, 1),
    "weekday": (0, 6),
    "workingday": (0, 1),
    "weathersit": (1, 4),
    "temp": (0, 1),
    "atemp": (0, 1),
    "hum": (0, 1),
    "windspeed": (0, 1),
    # Hourly rentals: the UCI maximum is 977, so 2000 flags impossible labels.
    "cnt": (0, 2000),
}

CATEGORY_RULES = {
    "season": list(range(1, 5)),
    "yr": [0, 1],
    "mnth": list(range(1, 13)),
    "hr": list(range(24)),
    "holiday": [0, 1],
    "weekday": list(range(7)),
    "workingday": [0, 1],
    "weathersit": list(range(1, 5)),
}
INTEGER_COLUMNS = ["instant", "cnt", *CATEGORY_RULES]

SUITE_NAME = "bike_sharing_ingestion_suite"
SUITE_PATH = Path(__file__).resolve().parent / "expectations" / (
    f"{SUITE_NAME}.json"
)


@dataclass
class ValidationSummary:
    file_path: str
    total_rows: int
    valid_rows: int
    invalid_rows: int
    invalid_percent: float
    criticality: str
    missing_columns: list[str]
    error_counts: dict[str, int]
    gx_success: bool
    gx_failed_expectations: int
    gx_report_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_expectation_suite() -> ExpectationSuite:
    expectations = []
    for column in REQUIRED_COLUMNS:
        expectations.append(ExpectColumnToExist(column=column))
        expectations.append(ExpectColumnValuesToNotBeNull(column=column))

    for column, (min_value, max_value) in RANGE_RULES.items():
        expectations.append(
            ExpectColumnValuesToBeBetween(
                column=column,
                min_value=min_value,
                max_value=max_value,
                mostly=1.0,
            )
        )

    for column, values in CATEGORY_RULES.items():
        expectations.append(
            ExpectColumnValuesToBeInSet(column=column, value_set=values)
        )
    expectations.append(ExpectColumnValuesToBeUnique(column="instant"))
    return ExpectationSuite(
        name=SUITE_NAME,
        expectations=expectations,
    )


def load_expectation_suite(path: Path | None = None) -> ExpectationSuite:
    """Load the reviewed suite artifact; regenerate it with
    ``python -m scripts.build_expectation_suite`` when the rules change."""
    suite_path = path or Path(os.getenv("GX_SUITE_PATH", SUITE_PATH))
    data = json.loads(suite_path.read_text(encoding="utf-8"))
    return ExpectationSuite(
        name=data["name"],
        expectations=data["expectations"],
        meta=data.get("meta"),
    )


DATA_DOCS_SITE_DIR = "local_site"
DEFAULT_DATA_DOCS_URL = "http://127.0.0.1:8081"


def site_url_to_path(url: str) -> str:
    # GX builds "file://" + absolute path, which on Windows is not a valid
    # file URI (file://C:\...), so urlparse would drop the drive letter.
    if not url.startswith("file://"):
        return url
    return str(Path(unquote(url[len("file://"):])))


def data_docs_report_url(report_path: str | None, base_url: str) -> str | None:
    """Map a Data Docs file path to its URL on the nginx data-docs server."""
    if not report_path:
        return None
    if report_path.startswith(("http://", "https://")):
        return report_path
    parts = Path(report_path).parts
    if DATA_DOCS_SITE_DIR not in parts:
        return None
    index = len(parts) - 1 - parts[::-1].index(DATA_DOCS_SITE_DIR)
    relative = "/".join(parts[index + 1:])
    if not relative:
        return None
    return f"{base_url.rstrip('/')}/{quote(relative)}"


def public_report_url(report_path: str | None) -> str | None:
    return data_docs_report_url(
        report_path,
        os.getenv("DATA_DOCS_PUBLIC_URL", DEFAULT_DATA_DOCS_URL),
    )


def run_gx_checkpoint(file_path: Path) -> tuple[bool, int, str | None]:
    gx_project_root = Path(os.getenv("GX_PROJECT_ROOT", "data/gx"))
    context = gx.get_context(mode="file", project_root_dir=gx_project_root)
    data_source = context.data_sources.add_or_update_pandas_filesystem(
        name="bike_sharing_files",
        base_directory=str(file_path.parent),
    )
    asset = data_source.add_csv_asset(name="ingested_file")
    batch_definition = asset.add_batch_definition_path(
        name="selected_file",
        path=file_path.name,
    )
    suite = context.suites.add_or_update(load_expectation_suite())
    validation_definition = context.validation_definitions.add_or_update(
        ValidationDefinition(
            name="bike_sharing_ingestion_validation",
            data=batch_definition,
            suite=suite,
        )
    )
    checkpoint = context.checkpoints.add_or_update(
        Checkpoint(
            name="bike_sharing_ingestion_checkpoint",
            validation_definitions=[validation_definition],
            result_format="SUMMARY",
        )
    )

    result = checkpoint.run()
    context.build_data_docs()
    failed_expectations = 0
    report_path = None
    for identifier, validation_result in result.run_results.items():
        failed_expectations += sum(
            1 for item in validation_result.results if not item.success
        )
        # Data Docs rebuilds historical pages too, so modification time cannot
        # identify this run. Resolve the checkpoint's validation identifier.
        for site in context.get_docs_sites_urls(
            resource_identifier=identifier,
            only_if_exists=True,
        ):
            url = site.get("site_url")
            if not url:
                continue
            report_path = site_url_to_path(url)
            break
    return bool(result.success), failed_expectations, report_path


def collect_invalid_row_indices(
    df: pd.DataFrame,
    missing_columns: list[str] | None = None,
) -> tuple[set[int], dict[str, int]]:
    invalid_indices: set[int] = set()
    error_counts = {
        "null_required_value": 0,
        "invalid_range": 0,
        "invalid_numeric_type": 0,
        "invalid_category": 0,
        "duplicate_instant": 0,
        "holiday_workingday_inconsistency": 0,
        "missing_required_column": 0,
    }

    if missing_columns:
        invalid_indices.update(int(index) for index in df.index)
        error_counts["missing_required_column"] = len(df)

    present_required_columns = [
        column for column in REQUIRED_COLUMNS if column in df.columns
    ]
    for index in df[df[present_required_columns].isna().any(axis=1)].index:
        invalid_indices.add(int(index))
        error_counts["null_required_value"] += 1

    for column in NUMERIC_COLUMNS:
        if column not in df.columns:
            continue
        numeric_values = pd.to_numeric(df[column], errors="coerce")
        invalid_type_mask = numeric_values.isna() & df[column].notna()
        if column in INTEGER_COLUMNS:
            invalid_type_mask |= numeric_values.notna() & (
                numeric_values % 1 != 0
            )
        bad_type_indices = df[invalid_type_mask].index
        for index in bad_type_indices:
            invalid_indices.add(int(index))
        error_counts["invalid_numeric_type"] += len(bad_type_indices)

    for column, values in CATEGORY_RULES.items():
        if column not in df.columns:
            continue
        numeric_values = pd.to_numeric(df[column], errors="coerce")
        bad_category_indices = df[
            numeric_values.notna() & ~numeric_values.isin(values)
        ].index
        invalid_indices.update(int(index) for index in bad_category_indices)
        error_counts["invalid_category"] += len(bad_category_indices)

    for column, (min_value, max_value) in RANGE_RULES.items():
        if column in CATEGORY_RULES:
            continue
        if column not in df.columns:
            continue
        numeric_values = pd.to_numeric(df[column], errors="coerce")
        invalid_range_mask = (
            (numeric_values < min_value) | (numeric_values > max_value)
        )
        bad_range_indices = df[invalid_range_mask.fillna(False)].index
        for index in bad_range_indices:
            invalid_indices.add(int(index))
        error_counts["invalid_range"] += len(bad_range_indices)

    if "instant" in df.columns:
        duplicate_indices = df[df["instant"].duplicated(keep=False)].index
        for index in duplicate_indices:
            invalid_indices.add(int(index))
        error_counts["duplicate_instant"] += len(duplicate_indices)

    if {"holiday", "workingday"}.issubset(df.columns):
        holiday = pd.to_numeric(df["holiday"], errors="coerce")
        workingday = pd.to_numeric(df["workingday"], errors="coerce")
        inconsistent_indices = df[(holiday == 1) & (workingday == 1)].index
        for index in inconsistent_indices:
            invalid_indices.add(int(index))
        error_counts["holiday_workingday_inconsistency"] += len(
            inconsistent_indices
        )

    return invalid_indices, error_counts


def determine_criticality(
    missing_columns: list[str],
    invalid_percent: float,
) -> str:
    if missing_columns or invalid_percent > 50:
        return "high"
    if 10 <= invalid_percent <= 50:
        return "medium"
    if 0 < invalid_percent < 10:
        return "low"
    return "none"


def validate_bike_data(
    file_path: Path,
) -> tuple[ValidationSummary, pd.DataFrame, pd.DataFrame]:
    df = pd.read_csv(file_path)
    missing_columns = [
        column for column in REQUIRED_COLUMNS if column not in df.columns
    ]
    try:
        gx_success, gx_failed_expectations, gx_report_path = run_gx_checkpoint(
            file_path
        )
    except Exception as exc:
        raise RuntimeError(
            "Great Expectations validation or Data Docs generation failed "
            f"for {file_path.name}"
        ) from exc
    if not gx_report_path:
        raise RuntimeError(
            f"Great Expectations produced no Data Docs report for "
            f"{file_path.name}"
        )
    invalid_indices, error_counts = collect_invalid_row_indices(
        df,
        missing_columns=missing_columns,
    )

    invalid_rows = len(invalid_indices)
    total_rows = len(df)
    invalid_percent = (invalid_rows / total_rows * 100) if total_rows else 0.0
    criticality = determine_criticality(missing_columns, invalid_percent)

    if invalid_indices:
        bad_df = df.loc[sorted(invalid_indices)].copy()
        good_df = df.drop(index=sorted(invalid_indices)).copy()
    else:
        bad_df = df.iloc[0:0].copy()
        good_df = df.copy()

    summary = ValidationSummary(
        file_path=str(file_path),
        total_rows=total_rows,
        valid_rows=len(good_df),
        invalid_rows=invalid_rows,
        invalid_percent=round(invalid_percent, 2),
        criticality=criticality,
        missing_columns=missing_columns,
        error_counts=error_counts,
        gx_success=gx_success,
        gx_failed_expectations=gx_failed_expectations,
        gx_report_path=gx_report_path,
    )
    return summary, good_df, bad_df
