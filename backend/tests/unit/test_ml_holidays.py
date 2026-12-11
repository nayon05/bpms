"""D-07: the holiday feature from the central calendar (pure)."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.ml.errors import HolidayCoverageError, InsufficientHistoryError, InvalidSeriesError
from app.ml.evaluation import EvalConfig, evaluate_series
from app.ml.features import (
    FEATURE_COLUMNS,
    HOLIDAY_FEATURE_COLUMNS,
    build_features,
    checked_feature_columns,
    feature_columns_for,
)
from app.ml.holidays import (
    HOLIDAY_COLUMN,
    HolidayContext,
    holiday_days_in,
    holiday_flags,
    require_covered,
)
from app.ml.pipeline import forecast_from_series, train_candidate
from tests.unit.synth import make_series

TZ = "Asia/Dhaka"
CFG = EvalConfig(
    model_name="hist_gbr",
    max_folds=2,
    min_train_days=28,
    test_days=7,
    step_days=7,
    horizons=(1, 6, 24),
)


def ctx(
    holidays: set[date] = frozenset(),
    start: date | None = date(2000, 1, 1),
    end: date | None = date(2100, 1, 1),
    revision: int = 3,
    version: int | None = 1,
) -> HolidayContext:
    return HolidayContext(frozenset(holidays), start, end, revision, version, TZ)


def test_flag_uses_the_business_date_of_the_interval_start_not_utc():
    # 2026-03-26 00:00 in Dhaka is 2026-03-25 18:00 UTC: the Dhaka date decides.
    ts = pd.Series(
        pd.to_datetime(
            [
                "2026-03-25T17:00:00Z",
                "2026-03-25T18:00:00Z",
                "2026-03-26T17:59:00Z",
                "2026-03-26T18:00:00Z",
            ]
        )
    )
    flags = holiday_flags(ts, ctx({date(2026, 3, 26)}))
    assert flags.tolist() == [0.0, 1.0, 1.0, 0.0]


def test_outside_the_declared_coverage_the_flag_is_unknown_never_zero():
    ts = pd.Series(
        pd.to_datetime(["2026-01-01T06:00:00Z", "2026-02-01T06:00:00Z", "2026-03-01T06:00:00Z"])
    )
    flags = holiday_flags(ts, ctx(set(), date(2026, 2, 1), date(2026, 2, 28)))
    assert np.isnan(flags.iloc[0]) and flags.iloc[1] == 0.0 and np.isnan(flags.iloc[2])
    assert (
        holiday_flags(ts, ctx(set(), None, None)).isna().all()
    )  # nothing declared = nothing known
    assert ctx(set(), date(2026, 2, 1), date(2026, 2, 28)).covers(
        date(2026, 2, 28)
    )  # inclusive end
    assert not ctx(set(), date(2026, 2, 1), date(2026, 2, 28)).covers(date(2026, 1, 31))


def test_require_covered_names_the_uncovered_range():
    rows = pd.DataFrame(
        {
            "target_ts": pd.to_datetime(
                ["2026-01-03T06:00:00Z", "2026-01-01T06:00:00Z", "2026-02-02T06:00:00Z"]
            )
        }
    )
    c = ctx(set(), date(2026, 2, 1), date(2026, 2, 28))
    rows[HOLIDAY_COLUMN] = holiday_flags(rows["target_ts"], c)
    with pytest.raises(
        HolidayCoverageError,
        match=r"2026-01-01 to 2026-01-03 \(2 uncovered day\(s\)\).*2026-02-01 to 2026-02-28",
    ):
        require_covered(rows, c, "Training")
    require_covered(rows.iloc[[2]], c, "Training")  # covered rows pass
    with pytest.raises(HolidayCoverageError, match="declared coverage is nothing"):
        require_covered(
            rows.assign(**{HOLIDAY_COLUMN: np.nan}), ctx(set(), None, None), "This forecast"
        )


def test_without_a_context_the_features_are_exactly_the_pre_d07_ones():
    s = make_series(days=10)
    plain = build_features(s, (1, 24))
    assert HOLIDAY_COLUMN not in plain.columns
    with_h = build_features(s, (1, 24), holidays=ctx({date(2026, 1, 5)}))
    pd.testing.assert_frame_equal(plain, with_h.drop(columns=[HOLIDAY_COLUMN]))
    on = with_h[with_h["target_ts"].dt.tz_convert(TZ).dt.date == date(2026, 1, 5)]
    assert len(on) and (on[HOLIDAY_COLUMN] == 1.0).all()
    assert (with_h.loc[~with_h.index.isin(on.index), HOLIDAY_COLUMN] == 0.0).all()


def test_the_flag_describes_the_target_and_never_reads_series_values():
    s = make_series(days=10)
    a = build_features(s, (1, 6), holidays=ctx({date(2026, 1, 5)}))
    perturbed = s.copy()
    perturbed.iloc[::3] = perturbed.iloc[::3] * 5
    b = build_features(perturbed, (1, 6), holidays=ctx({date(2026, 1, 5)}))
    assert a[HOLIDAY_COLUMN].equals(b[HOLIDAY_COLUMN])


def test_feature_sets_and_stored_column_checks():
    assert feature_columns_for(False) == list(FEATURE_COLUMNS)
    assert (
        feature_columns_for(True)
        == [*FEATURE_COLUMNS, HOLIDAY_COLUMN]
        == list(HOLIDAY_FEATURE_COLUMNS)
    )
    assert checked_feature_columns(list(FEATURE_COLUMNS)) == list(FEATURE_COLUMNS)
    assert checked_feature_columns(list(HOLIDAY_FEATURE_COLUMNS)) == list(HOLIDAY_FEATURE_COLUMNS)
    assert checked_feature_columns(None) == list(
        FEATURE_COLUMNS
    )  # pre-D-07 model without a stored list
    for bad in (
        [],
        "x",
        [*FEATURE_COLUMNS, "made_up"],
        list(reversed(FEATURE_COLUMNS)),
        list(FEATURE_COLUMNS)[:-1],
    ):
        with pytest.raises(InvalidSeriesError):
            checked_feature_columns(bad)


def test_training_with_holidays_records_them_and_counts_how_few_examples_there_were():
    s = make_series(days=60)
    c = ctx({date(2026, 1, 20), date(2026, 2, 21), date(2027, 1, 1)})
    out = train_candidate(s, CFG, c)
    assert out.feature_columns == list(HOLIDAY_FEATURE_COLUMNS)
    h = out.evaluation["holidays"]
    assert (
        h["used"] is True
        and h["calendar_revision"] == 3
        and h["coverage_version"] == 1
        and h["holiday_days_in_history"] == 2
    )
    assert any("2 holiday day(s)" in note for note in out.evaluation["limitations"])
    plain = train_candidate(s, CFG)
    assert plain.feature_columns == list(FEATURE_COLUMNS) and plain.evaluation["holidays"] == {
        "used": False
    }
    assert any(
        "trained without the holiday feature" in note for note in plain.evaluation["limitations"]
    )


def test_training_refuses_an_uncovered_history_but_too_little_history_wins():
    s = make_series(days=60)
    with pytest.raises(
        HolidayCoverageError, match="Training needs the holiday calendar for 2026-01-01"
    ):
        train_candidate(s, CFG, ctx(set(), date(2026, 1, 15), date(2026, 12, 31)))
    with pytest.raises(InsufficientHistoryError):
        evaluate_series(make_series(days=6), CFG, ctx(set(), None, None))


def test_forecasting_uses_the_given_calendar_and_refuses_uncovered_targets():
    s = make_series(days=60)
    full = ctx(set())
    out = train_candidate(s, CFG, full)
    last = s.last_valid_index()
    now = last + pd.Timedelta(hours=1)
    plain = forecast_from_series(out.model, s, (1, 6, 24), now, 12, holidays=full)
    tomorrow = (last + pd.Timedelta(hours=24)).tz_convert(TZ).date()
    marked = forecast_from_series(out.model, s, (1, 6, 24), now, 12, holidays=ctx({tomorrow}))
    assert [r[0] for r in marked.rows] == [1, 6, 24]
    # trained on a history without holidays, the model cannot have learned anything about them: flagging changes nothing
    assert [r[2] for r in marked.rows] == [r[2] for r in plain.rows]
    with pytest.raises(HolidayCoverageError, match="This forecast"):
        forecast_from_series(
            out.model,
            s,
            (1, 6, 24),
            now,
            12,
            holidays=ctx(set(), date(2026, 1, 1), last.tz_convert(TZ).date()),
        )


def test_holiday_days_in_counts_distinct_dates_only():
    rows = pd.DataFrame({"target_ts": pd.date_range("2026-01-01", periods=72, freq="h", tz=TZ)})
    assert holiday_days_in(rows, ctx({date(2026, 1, 2), date(2026, 1, 9)})) == 1


def test_evaluation_itself_refuses_uncovered_history():
    with pytest.raises(HolidayCoverageError, match="Training needs the holiday calendar"):
        evaluate_series(
            make_series(days=60), CFG, ctx(set(), date(2026, 1, 15), date(2026, 12, 31))
        )
