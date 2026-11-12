"""Split hour.csv once, chronologically, into the three fixed slices.

- base.csv           first 56%: trains the first champion
- incoming_pool.csv  next 24%: the only source of files staged into raw_data
- test.csv           last 20%: frozen evaluation set, never ingested

    python -m scripts.prepare_training_data [--force]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/raw/hour.csv"
TRAINING_DIR = ROOT / "data/training"
TEST_FRACTION = 0.2
BASE_SHARE_OF_TRAIN = 0.7


def prepare(force: bool = False) -> dict[str, int]:
    if (TRAINING_DIR / "base.csv").exists() and not force:
        return {
            name: len(pd.read_csv(TRAINING_DIR / f"{name}.csv"))
            for name in ("base", "incoming_pool", "test")
        }
    frame = pd.read_csv(SOURCE).sort_values("instant")
    boundary = int(len(frame) * (1 - TEST_FRACTION))
    base_end = int(boundary * BASE_SHARE_OF_TRAIN)
    TRAINING_DIR.mkdir(parents=True, exist_ok=True)
    frame.iloc[:base_end].to_csv(TRAINING_DIR / "base.csv", index=False)
    frame.iloc[base_end:boundary].to_csv(
        TRAINING_DIR / "incoming_pool.csv", index=False
    )
    frame.iloc[boundary:].to_csv(TRAINING_DIR / "test.csv", index=False)
    return {
        "base": base_end,
        "incoming_pool": boundary - base_end,
        "test": len(frame) - boundary,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true",
                        help="rewrite the slices even if they exist")
    print(prepare(parser.parse_args().force))
