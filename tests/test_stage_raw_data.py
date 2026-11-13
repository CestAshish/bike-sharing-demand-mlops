from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from dags.prediction_dag import find_new_good_files, write_processed_files
from scripts.prepare_defense_demo import (
    DEMO_FILE_NAMES,
    RESERVED_SETS,
    ROWS_PER_SET,
    deal_demo_set,
    load_reserve,
    read_demo_instants,
)
from scripts.stage_raw_data import stage


POOL_ROWS = 500


@pytest.fixture
def paths(tmp_path: Path) -> dict[str, Path]:
    pool = pd.DataFrame(
        [
            {
                "instant": index + 1,
                "dteday": "2012-03-01",
                "season": 1,
                "yr": 1,
                "mnth": 3,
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
            for index in range(POOL_ROWS)
        ]
    )
    pool_path = tmp_path / "pool.csv"
    pool.to_csv(pool_path, index=False)
    return {
        "pool": pool_path,
        "raw": tmp_path / "raw",
        "state": tmp_path / "state" / "staged.json",
        "demo": tmp_path / "demo",
        "reserve": tmp_path / "state" / "reserve.json",
    }


def stage_files(paths: dict[str, Path], files: int) -> list[Path]:
    return stage(
        files,
        pool_path=paths["pool"],
        raw_dir=paths["raw"],
        state_path=paths["state"],
        demo_dir=paths["demo"],
        reserve_path=paths["reserve"],
    )


def deal(paths: dict[str, Path]) -> list[Path]:
    return deal_demo_set(
        paths["pool"], paths["demo"], paths["reserve"], paths["state"],
    )


def clean_demo_instants(demo_dir: Path) -> set[int]:
    instants: set[int] = set()
    for name in DEMO_FILE_NAMES[1:4]:
        instants |= set(pd.read_csv(demo_dir / name)["instant"])
    return instants


def staged_instants(files: list[Path]) -> set[int]:
    instants: set[int] = set()
    for path in files:
        instants |= set(pd.read_csv(path)["instant"])
    return instants


def test_staging_never_uses_demo_or_reserved_rows(paths) -> None:
    deal(paths)
    protected = read_demo_instants(paths["demo"]) | set(
        json.loads(paths["reserve"].read_text(encoding="utf-8"))["instants"]
    )

    # 500 rows, 300 reserved: more files than are left forces a restart too.
    files = stage_files(paths, 25)

    assert staged_instants(files)
    assert not staged_instants(files) & protected


def test_reserve_excludes_rows_staged_before_it_exists(paths) -> None:
    paths["state"].parent.mkdir(parents=True)
    staged = list(range(1, 51))
    paths["state"].write_text(
        json.dumps({"staged": staged, "files_written": 5}), encoding="utf-8",
    )

    reserve = load_reserve(
        paths["pool"], paths["demo"], paths["reserve"], paths["state"],
    )

    assert len(reserve) == ROWS_PER_SET * RESERVED_SETS
    assert not set(reserve) & set(staged)


def test_each_demo_set_has_rows_never_used_before(paths) -> None:
    deal(paths)
    first = clean_demo_instants(paths["demo"])

    deal(paths)
    second = clean_demo_instants(paths["demo"])

    assert len(first) == len(second) == 30
    assert not first & second


def test_new_demo_set_is_scored_again_by_the_prediction_dag(paths) -> None:
    good_dir = paths["raw"].parent / "good"
    good_dir.mkdir()
    state_file = paths["raw"].parent / "predicted.json"
    good_file = good_dir / "02_clean_good.csv"

    deal(paths)
    good_file.write_bytes((paths["demo"] / "02_clean.csv").read_bytes())
    write_processed_files(state_file, [str(good_file)])
    assert find_new_good_files(str(good_dir), str(state_file)) == []

    deal(paths)
    good_file.write_bytes((paths["demo"] / "02_clean.csv").read_bytes())
    assert find_new_good_files(str(good_dir), str(state_file)) == [
        str(good_file)
    ]


def test_exhausted_reserve_fails_with_clear_message(paths) -> None:
    for _ in range(RESERVED_SETS):
        deal(paths)

    with pytest.raises(ValueError, match="reserved rows left"):
        deal(paths)
