"""Drip labelled 10-row files from the incoming pool into data/raw_data.

This is how monitoring history is generated: the real ingestion, prediction
and training DAGs process these files, so every dashboard point comes from
the pipeline, never from rows inserted by hand.

    # one file a minute for two hours, 30% of files corrupted
    python -m scripts.stage_raw_data --files 120 --every 60 --error-rate 0.3

    # drift episode: summer 2012 only (warm temperatures)
    python -m scripts.stage_raw_data --files 30 --every 60 --months 6,7,8

Rows are drawn in time order and never staged twice; when the pool is used
up the history restarts from the beginning (those rows are then not "new"
for training, but they still feed predictions and monitoring). Rows reserved
for the demo files are never staged, so they stay new for training on the day.
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

import pandas as pd

from scripts.generate_data_errors import inject_errors
from scripts.prepare_defense_demo import load_reserve, read_demo_instants


ROOT = Path(__file__).resolve().parents[1]
POOL_PATH = ROOT / "data/training/incoming_pool.csv"
RAW_DIR = ROOT / "data/raw_data"
STATE_PATH = ROOT / "data/stage_state/staged_instants.json"
DEMO_DIR = ROOT / "demo_data/defense1"
RESERVE_PATH = ROOT / "data/stage_state/demo_reserve.json"
ROWS_PER_FILE = 10


def read_state(path: Path) -> dict:
    if not path.exists():
        return {"staged": [], "files_written": 0}
    return json.loads(path.read_text(encoding="utf-8"))


def write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    temporary.replace(path)


def next_rows(
    pool: pd.DataFrame, staged: set[int], months: set[int] | None,
    reserved: set[int] | None = None,
) -> tuple[pd.DataFrame, bool]:
    candidates = pool if not months else pool[pool["mnth"].isin(months)]
    candidates = candidates[~candidates["instant"].isin(reserved or set())]
    fresh = candidates[~candidates["instant"].isin(staged)]
    restarted = len(fresh) < ROWS_PER_FILE
    if restarted:
        fresh = candidates
    return fresh.head(ROWS_PER_FILE), restarted


def corrupt(frame: pd.DataFrame, rng: random.Random) -> pd.DataFrame:
    """A random mix of the error types, sometimes a missing column."""
    def chance() -> float:
        return rng.choice([0.0, 0.0, 0.1, 0.2, 0.3, 0.6])

    return inject_errors(
        frame,
        null_probability=chance(),
        range_probability=chance(),
        category_probability=chance(),
        type_probability=chance(),
        duplicate_probability=chance(),
        inconsistency_probability=chance(),
        outlier_probability=chance(),
        schema_probability=0.08,
        seed=rng.randrange(1_000_000),
    )


def stage(
    files: int,
    error_rate: float = 0.0,
    months: set[int] | None = None,
    every: float = 0.0,
    seed: int | None = None,
    pool_path: Path = POOL_PATH,
    raw_dir: Path = RAW_DIR,
    state_path: Path = STATE_PATH,
    demo_dir: Path = DEMO_DIR,
    reserve_path: Path = RESERVE_PATH,
) -> list[Path]:
    if not 0 <= error_rate <= 1:
        raise ValueError("--error-rate must be between 0 and 1")
    pool = pd.read_csv(pool_path).sort_values("instant")
    rng = random.Random(seed)
    raw_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for index in range(files):
        state = read_state(state_path)
        staged = set(state["staged"])
        # Re-read each file: a new demo set can be dealt during a long session.
        reserved = read_demo_instants(demo_dir) | set(
            load_reserve(pool_path, demo_dir, reserve_path, state_path)
        )
        rows, restarted = next_rows(pool, staged, months, reserved)
        if restarted:
            print("Incoming pool used up; restarting from its beginning")
            staged = set()
        number = state["files_written"] + 1
        frame = corrupt(rows, rng) if rng.random() < error_rate else rows
        path = raw_dir / f"stream_{number:05d}.csv"
        frame.to_csv(path, index=False)
        staged |= set(rows["instant"].astype(int))
        write_state(state_path, {"staged": sorted(staged),
                                 "files_written": number})
        written.append(path)
        print(f"{time.strftime('%H:%M:%S')} staged {path.name}"
              f"{' (corrupted)' if frame is not rows else ''}")
        if every and index < files - 1:
            time.sleep(every)
    return written


def parse_months(value: str | None) -> set[int] | None:
    if not value:
        return None
    return {int(month) for month in value.split(",")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--files", type=int, default=1)
    parser.add_argument("--error-rate", type=float, default=0.0)
    parser.add_argument("--months", help="comma-separated, e.g. 6,7,8")
    parser.add_argument("--every", type=float, default=0.0,
                        help="seconds between files (0 = all at once)")
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    stage(args.files, args.error_rate, parse_months(args.months),
          args.every, args.seed)
