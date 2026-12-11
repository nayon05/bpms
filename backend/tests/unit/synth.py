"""Synthetic series for PIPELINE tests only. Results on these say nothing about real-data accuracy."""

import numpy as np
import pandas as pd


def make_series(
    days: int = 80,
    seed: int = 0,
    missing_frac: float = 0.0,
    start: str = "2026-01-01",
    tz: str = "Asia/Dhaka",
) -> pd.Series:
    idx = pd.date_range(start, periods=days * 24, freq="h", tz=tz)
    rng = np.random.default_rng(seed)
    hour, dow = idx.hour.to_numpy(), idx.day_of_week.to_numpy()
    base = (
        100
        + 30 * np.sin(2 * np.pi * (hour - 6) / 24)
        + 10 * np.sin(4 * np.pi * hour / 24)
        - 12 * (dow >= 5)
    )
    noise = rng.normal(0, 2.0, len(idx))
    ar = np.zeros(len(idx))
    for i in range(1, len(idx)):
        ar[i] = (
            0.9 * ar[i - 1] + noise[i]
        )  # autocorrelated deviations: recent values are informative
    values = np.clip(base + np.linspace(0, 8, len(idx)) + ar, 0, None)
    s = pd.Series(values, index=idx)
    if missing_frac:
        s[rng.random(len(idx)) < missing_frac] = np.nan
    return s
