from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.training import lifecycle


def make_frame(start: int, rows: int, seed: int, warm: bool = False):
    rng = np.random.default_rng(seed)
    hr = np.arange(start, start + rows) % 24
    temp = rng.uniform(0.5, 0.9, rows) if warm else rng.uniform(0.1, 0.6, rows)
    frame = pd.DataFrame({
        "instant": np.arange(start, start + rows),
        "dteday": "2012-01-01",
        "season": rng.integers(1, 5, rows),
        "yr": 1,
        "mnth": rng.integers(1, 13, rows),
        "hr": hr,
        "holiday": 0,
        "weekday": rng.integers(0, 7, rows),
        "workingday": 1,
        "weathersit": rng.choice([1, 1, 1, 2, 3], rows),
        "temp": temp,
        "atemp": temp,
        "hum": rng.uniform(0.2, 0.9, rows),
        "windspeed": rng.uniform(0, 0.5, rows),
    })
    peak = np.where(np.isin(hr, [8, 17, 18]), 300, 60)
    frame["cnt"] = (peak + 200 * temp + rng.normal(0, 10, rows)).clip(0)
    frame["cnt"] = frame["cnt"].round().astype(int)
    return frame


def test_statistics_have_fixed_temp_bins_and_all_categories():
    frame = make_frame(1, 200, seed=3)
    stats = lifecycle.compute_statistics(frame)
    temp = stats["numerical"]["temp"]
    assert temp["bin_edges"][0] == 0 and temp["bin_edges"][-1] == 1
    assert len(temp["proportions"]) == 10
    assert sum(temp["proportions"]) == pytest.approx(1)
    assert set(stats["categorical"]["weathersit"]) == {"1", "2", "3", "4"}
    assert stats["categorical"]["weathersit"]["4"] == 0
    assert stats["target"]["cnt"]["p99"] >= stats["target"]["cnt"]["mean"]
    assert stats["rows"] == 200
