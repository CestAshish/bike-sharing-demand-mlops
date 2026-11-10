from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]


def prepare():
    frame = pd.read_csv(ROOT / "data/raw/hour.csv").sort_values("instant")
    boundary = int(len(frame) * 0.8)
    base_end = int(boundary * 0.7)
    directory = ROOT / "data/training"
    directory.mkdir(parents=True, exist_ok=True)
    frame.iloc[:base_end].to_csv(directory / "base.csv", index=False)
    frame.iloc[boundary:].to_csv(directory / "test.csv", index=False)
    frame.iloc[base_end:boundary].to_csv(
        directory / "incoming_pool.csv", index=False
    )
    print(
        {
            "base": base_end,
            "incoming": boundary - base_end,
            "held_out": len(frame) - boundary,
        }
    )


def stage_batches(count: int, offset: int = 0):
    pool = pd.read_csv(ROOT / "data/training/incoming_pool.csv")
    if offset < 0 or count < 1 or (offset + count) * 10 > len(pool):
        raise ValueError("Requested batches exceed the labelled incoming pool")
    directory = ROOT / "data/raw_data"
    directory.mkdir(parents=True, exist_ok=True)
    for number in range(offset, offset + count):
        start, end = number * 10, (number + 1) * 10
        pool.iloc[start:end].to_csv(
            directory / f"labelled_{number:04d}.csv",
            index=False,
        )
    print(f"Staged {count} labelled CSVs of exactly 10 rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=int, default=0)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    if not (ROOT / "data/training/base.csv").exists():
        prepare()
    if args.stage:
        stage_batches(args.stage, args.offset)
