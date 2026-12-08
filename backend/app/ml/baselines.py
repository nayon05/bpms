"""Seasonal baselines (PURE). They read columns of the feature frame; no fitting, hence fully reproducible."""
import pandas as pd

BASELINES = {
    "seasonal_day": "seasonal_target_24",    # same hour of the previous day (relative to the TARGET)
    "seasonal_week": "seasonal_target_168",  # same hour of the previous week
}


def predict_baseline(features: pd.DataFrame, name: str) -> pd.Series:
    """NaN where the seasonal reference value is missing (never filled with something invented)."""
    return features[BASELINES[name]].astype(float).copy()
