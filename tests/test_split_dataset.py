from __future__ import annotations

import pandas as pd

from scripts.split_dataset import DEFAULT_COLUMNS, ROWS_PER_FILE, split_dataset


def test_split_dataset_creates_exactly_10_rows_per_file(tmp_path) -> None:
    dataset_path = tmp_path / "input.csv"
    output_dir = tmp_path / "raw_data"
    rows = []
    for index in range(30):
        rows.append(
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
                "temp": 0.4,
                "atemp": 0.4,
                "hum": 0.5,
                "windspeed": 0.2,
                "casual": 1,
                "registered": 2,
                "cnt": 3,
            }
        )
    pd.DataFrame(rows).to_csv(dataset_path, index=False)

    generated_files = split_dataset(
        dataset_path,
        output_dir,
        number_of_files=3,
    )

    assert len(generated_files) == 3
    for generated_file in generated_files:
        batch = pd.read_csv(generated_file)
        assert len(batch) == ROWS_PER_FILE
        assert list(batch.columns) == DEFAULT_COLUMNS


def test_split_dataset_never_uses_holdout_rows(tmp_path) -> None:
    dataset_path = tmp_path / "input.csv"
    holdout_path = tmp_path / "test.csv"
    rows = [
        {column: 1 for column in DEFAULT_COLUMNS} | {"instant": index}
        for index in range(40)
    ]
    frame = pd.DataFrame(rows)
    frame.to_csv(dataset_path, index=False)
    frame[frame["instant"] >= 20].to_csv(holdout_path, index=False)

    generated = split_dataset(
        dataset_path,
        tmp_path / "raw_data",
        number_of_files=2,
        holdout_path=holdout_path,
    )

    used = pd.concat(pd.read_csv(path) for path in generated)["instant"]
    assert set(used) == set(range(20))


def test_split_dataset_fails_when_holdout_leaves_too_few_rows(
    tmp_path,
) -> None:
    import pytest

    dataset_path = tmp_path / "input.csv"
    frame = pd.DataFrame(
        [{column: 1 for column in DEFAULT_COLUMNS} | {"instant": index}
         for index in range(20)]
    )
    frame.to_csv(dataset_path, index=False)
    frame.iloc[5:].to_csv(tmp_path / "test.csv", index=False)

    with pytest.raises(ValueError, match="rows are required"):
        split_dataset(
            dataset_path,
            tmp_path / "raw_data",
            number_of_files=1,
            holdout_path=tmp_path / "test.csv",
        )
