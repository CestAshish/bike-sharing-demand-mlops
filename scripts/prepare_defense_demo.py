"""Build the five demo files from pool rows reserved for the demo.

Training only counts rows it has never used as new, and the prediction DAG
skips files it has already scored. A demo file must therefore hold fresh rows
every time. Each run deals the next set of rows from a reserve that
``scripts.stage_raw_data`` never touches, so run this again after a rehearsal:

    python -m scripts.prepare_defense_demo
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from scripts.generate_data_errors import inject_errors
from scripts.split_dataset import DEFAULT_COLUMNS, ROWS_PER_FILE


PROJECT_ROOT = Path(__file__).resolve().parents[1]
# Labelled rows outside the base training set and the frozen test set.
DEFAULT_DATASET_PATH = PROJECT_ROOT / "data" / "training" / "incoming_pool.csv"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "demo_data" / "defense1"
STAGE_STATE_DIR = PROJECT_ROOT / "data" / "stage_state"
DEFAULT_RESERVE_PATH = STAGE_STATE_DIR / "demo_reserve.json"
DEFAULT_STAGE_STATE_PATH = STAGE_STATE_DIR / "staged_instants.json"
DEMO_FILE_NAMES = [
    "01_all_invalid.csv",
    "02_clean.csv",
    "03_clean.csv",
    "04_clean.csv",
    "05_mixed.csv",
]
ROWS_PER_SET = len(DEMO_FILE_NAMES) * ROWS_PER_FILE
RESERVED_SETS = 6


def read_demo_instants(demo_dir: Path) -> set[int]:
    """Row ids in the current demo files (corrupted ids are ignored)."""
    instants: set[int] = set()
    for name in DEMO_FILE_NAMES:
        path = demo_dir / name
        if path.exists():
            frame = pd.read_csv(path)
            if "instant" in frame:
                values = pd.to_numeric(frame["instant"], errors="coerce")
                instants |= set(values.dropna().astype(int))
    return instants


def load_reserve(
    pool_path: Path = DEFAULT_DATASET_PATH,
    demo_dir: Path = DEFAULT_OUTPUT_DIR,
    reserve_path: Path = DEFAULT_RESERVE_PATH,
    stage_state_path: Path = DEFAULT_STAGE_STATE_PATH,
    seed: int = 42,
) -> list[int]:
    """Return the unused reserved rows, setting them aside on first use.

    The reserve is created from rows that were never staged and are not in
    the current demo files, so every set it deals is new for training.
    """
    if reserve_path.exists():
        return json.loads(reserve_path.read_text(encoding="utf-8"))["instants"]
    used = read_demo_instants(demo_dir)
    if stage_state_path.exists():
        state = json.loads(stage_state_path.read_text(encoding="utf-8"))
        used |= set(state["staged"])
    pool = pd.read_csv(pool_path)
    reserve = [
        int(instant) for instant in
        pool.loc[~pool["instant"].isin(used), "instant"].sample(
            n=ROWS_PER_SET * RESERVED_SETS, random_state=seed,
        )
    ]
    save_reserve(reserve_path, reserve)
    return reserve


def save_reserve(reserve_path: Path, instants: list[int]) -> None:
    reserve_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = reserve_path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"instants": instants}), encoding="utf-8")
    temporary.replace(reserve_path)


def deal_demo_set(
    dataset_path: Path = DEFAULT_DATASET_PATH,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    reserve_path: Path = DEFAULT_RESERVE_PATH,
    stage_state_path: Path = DEFAULT_STAGE_STATE_PATH,
    seed: int = 42,
) -> list[Path]:
    """Write demo files from the next reserved rows and use those rows up."""
    reserve = load_reserve(
        dataset_path, output_dir, reserve_path, stage_state_path, seed,
    )
    if len(reserve) < ROWS_PER_SET:
        raise ValueError(
            f"Only {len(reserve)} reserved rows left, need {ROWS_PER_SET}. "
            f"Delete {reserve_path} to reserve rows from the remaining pool."
        )
    generated = prepare_demo_files(
        dataset_path, output_dir, seed, instants=reserve[:ROWS_PER_SET],
    )
    save_reserve(reserve_path, reserve[ROWS_PER_SET:])
    return generated


def prepare_demo_files(
    dataset_path: Path,
    output_dir: Path,
    seed: int = 42,
    instants: list[int] | None = None,
) -> list[Path]:
    source = pd.read_csv(dataset_path)
    missing_columns = [
        column for column in DEFAULT_COLUMNS if column not in source.columns
    ]
    if missing_columns:
        raise ValueError(
            f"Missing required columns: {', '.join(missing_columns)}"
        )

    required_rows = len(DEMO_FILE_NAMES) * ROWS_PER_FILE
    if len(source) < required_rows:
        raise ValueError(
            f"Dataset must contain at least {required_rows} rows"
        )

    if instants is None:
        selected = source[DEFAULT_COLUMNS].sample(
            n=required_rows,
            random_state=seed,
        ).reset_index(drop=True)
    else:
        selected = source.set_index("instant", drop=False).loc[
            instants, DEFAULT_COLUMNS
        ].reset_index(drop=True)
    batches = [
        selected.iloc[
            index * ROWS_PER_FILE:(index + 1) * ROWS_PER_FILE
        ].copy()
        for index in range(len(DEMO_FILE_NAMES))
    ]

    batches[0] = inject_errors(
        batches[0],
        null_probability=1,
        range_probability=1,
        category_probability=1,
        type_probability=1,
        duplicate_probability=1,
        inconsistency_probability=1,
        outlier_probability=1,
        schema_probability=1,
        seed=seed,
    )

    mixed = batches[4]
    mixed.loc[mixed.index[0], "atemp"] = pd.NA
    mixed.loc[mixed.index[1], "hum"] = 2.5
    mixed["windspeed"] = mixed["windspeed"].astype("object")
    mixed.loc[mixed.index[2], "windspeed"] = "not_a_number"

    output_dir.mkdir(parents=True, exist_ok=True)
    generated_files = []
    for file_name, batch in zip(DEMO_FILE_NAMES, batches):
        output_path = output_dir / file_name
        batch.to_csv(output_path, index=False)
        generated_files.append(output_path)

    manifest = {
        "rows_per_file": ROWS_PER_FILE,
        "files": {
            "01_all_invalid.csv": {
                "expected_criticality": "high",
                "expected_good_rows": 0,
                "expected_bad_rows": 10,
                "expected_alert": True,
            },
            "02_clean.csv": {
                "expected_criticality": "none",
                "expected_good_rows": 10,
                "expected_bad_rows": 0,
                "expected_alert": False,
            },
            "03_clean.csv": {
                "expected_criticality": "none",
                "expected_good_rows": 10,
                "expected_bad_rows": 0,
                "expected_alert": False,
            },
            "04_clean.csv": {
                "expected_criticality": "none",
                "expected_good_rows": 10,
                "expected_bad_rows": 0,
                "expected_alert": False,
            },
            "05_mixed.csv": {
                "expected_criticality": "medium",
                "expected_good_rows": 7,
                "expected_bad_rows": 3,
                "expected_alert": True,
            },
        },
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    return generated_files


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Prepare the five required Defense 1 demo files."
    )
    parser.add_argument(
        "dataset_path",
        type=Path,
        nargs="?",
        default=DEFAULT_DATASET_PATH,
    )
    parser.add_argument(
        "output_dir",
        type=Path,
        nargs="?",
        default=DEFAULT_OUTPUT_DIR,
    )
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    generated = deal_demo_set(
        dataset_path=args.dataset_path,
        output_dir=args.output_dir,
        seed=args.seed,
    )
    print(f"Prepared {len(generated)} demo files in {args.output_dir}")


if __name__ == "__main__":
    main()
