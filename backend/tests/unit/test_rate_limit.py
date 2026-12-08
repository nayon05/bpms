from app.core.rate_limit import SlidingWindowLimiter


def test_blocks_after_limit_then_recovers() -> None:
    t = [0.0]
    lim = SlidingWindowLimiter(3, 60, clock=lambda: t[0])
    assert all(lim.allow("k")[0] for _ in range(3))
    ok, retry = lim.allow("k")
    assert not ok and 59 <= retry <= 60
    t[0] = 61
    assert lim.allow("k")[0]


def test_keys_are_independent_and_reset_works() -> None:
    lim = SlidingWindowLimiter(1, 60, clock=lambda: 0.0)
    assert lim.allow("a")[0] and not lim.allow("a")[0] and lim.allow("b")[0]
    lim.reset("a")
    assert lim.allow("a")[0]
