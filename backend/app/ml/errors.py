class InsufficientHistoryError(ValueError):
    """Not enough usable history for conservative rolling-origin evaluation."""


class InvalidSeriesError(ValueError):
    """The input series violates basic requirements (regular hourly tz-aware grid, finite non-negative values)."""


class ModelUnavailable(RuntimeError):
    """A requested model implementation is not installed."""


class HolidayCoverageError(ValueError):
    """D-07: a date the holiday feature needs lies outside the declared holiday-calendar coverage (never treated as 'no holiday')."""
