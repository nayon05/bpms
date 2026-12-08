"""Only failed guesses count; successes never lock anyone out or wipe an address's record."""
from app.core.login_throttle import LoginThrottle
from app.core.rate_limit import SlidingWindowLimiter


def make(pair=5, ip=30, window=300.0):
    t = [0.0]
    clock = lambda: t[0]  # noqa: E731
    return LoginThrottle(SlidingWindowLimiter(pair, window, clock=clock),
                         SlidingWindowLimiter(ip, window, clock=clock)), t


def fail(th, ip="1.1.1.1", email="a@x.co", n=1):
    for _ in range(n):
        assert th.blocked_for(ip, email) is None
        th.record_failure(ip, email)


def test_limiter_check_records_nothing_and_record_counts():
    t = [0.0]
    lim = SlidingWindowLimiter(2, 60, clock=lambda: t[0])
    for _ in range(10):
        assert lim.check("k") == (True, 0.0)
    lim.record("k")
    lim.record("k")
    ok, retry = lim.check("k")
    assert not ok and 59 <= retry <= 60
    assert lim.check("other")[0]
    t[0] = 61
    assert lim.check("k")[0]


def test_unlimited_successful_sign_ins_never_block_anyone():
    th, _ = make()
    for _ in range(500):
        assert th.blocked_for("10.0.0.1", "ok@x.co") is None
        th.record_success("10.0.0.1", "ok@x.co")


def test_an_office_of_many_users_signing_in_from_one_address_is_never_throttled():
    th, _ = make(pair=5, ip=30)
    for user in range(200):                       # 200 honest sign-ins through one NAT address
        email = f"user{user}@x.co"
        assert th.blocked_for("203.0.113.5", email) is None
        th.record_success("203.0.113.5", email)


def test_five_failures_block_the_sixth_attempt_for_that_account_only():
    th, _ = make()
    fail(th, n=5)
    wait = th.blocked_for("1.1.1.1", "a@x.co")
    assert wait is not None and 1 <= wait <= 300
    assert th.blocked_for("1.1.1.1", "someone-else@x.co") is None       # other accounts unaffected
    # the same account from another address is unaffected
    assert th.blocked_for("2.2.2.2", "a@x.co") is None


def test_a_success_clears_that_accounts_own_failures():
    th, _ = make()
    fail(th, n=4)
    th.record_success("1.1.1.1", "a@x.co")
    fail(th, n=4)                          # would be the 8th failure without the reset
    assert th.blocked_for("1.1.1.1", "a@x.co") is None


def test_a_success_never_wipes_the_addresss_record_of_guesses():
    th, _ = make(pair=100, ip=30)
    for i in range(30):
        th.record_failure("9.9.9.9", f"victim{i}@x.co")                 # guessing many accounts
    assert th.blocked_for("9.9.9.9", "attacker@x.co") is not None       # the address is blocked ...
    # the attacker's own account succeeding does not lift the block on the address
    th.record_success("9.9.9.9", "attacker@x.co")
    assert th.blocked_for("9.9.9.9", "attacker@x.co") is not None


def test_the_address_limit_counts_failures_across_accounts():
    th, _ = make(pair=5, ip=30)
    for i in range(30):
        th.record_failure("9.9.9.9", f"user{i}@x.co")
    assert th.blocked_for("9.9.9.9", "brand-new@x.co") is not None
    assert th.blocked_for("8.8.8.8", "brand-new@x.co") is None


def test_asking_while_blocked_does_not_extend_the_block_and_the_block_expires():
    th, t = make(window=300)
    fail(th, n=5)
    first = th.blocked_for("1.1.1.1", "a@x.co")
    for _ in range(100):
        th.blocked_for("1.1.1.1", "a@x.co")        # hammering does not add events
    t[0] = 100
    later = th.blocked_for("1.1.1.1", "a@x.co")
    assert later is not None and later < first
    t[0] = 301
    assert th.blocked_for("1.1.1.1", "a@x.co") is None


def test_the_retry_time_is_the_longer_of_the_two_blocks():
    th, t = make(pair=2, ip=3, window=100)
    th.record_failure("1.1.1.1", "c@x.co")           # t=0: the address's oldest failure
    t[0] = 40
    th.record_failure("1.1.1.1", "a@x.co")
    t[0] = 50
    th.record_failure("1.1.1.1", "a@x.co")           # now both limits are exhausted
    # the address frees up at t=100 (50 s away) but a@x.co only at t=140 (90 s away): telling the
    # caller to retry sooner than the longer wait would send them straight into another refusal
    assert th.blocked_for("1.1.1.1", "a@x.co") == 90.0


def test_email_case_and_whitespace_do_not_make_a_new_account_and_a_missing_address_is_one_bucket():
    th, _ = make()
    for variant in ["A@X.co", " a@x.co ", "a@X.CO", "a@x.co", "A@x.co"]:
        th.record_failure("1.1.1.1", variant)
    assert th.blocked_for("1.1.1.1", "a@x.co") is not None
    for _ in range(30):
        th.record_failure(None, "u@x.co")
    # all unknown addresses share one bucket
    assert th.blocked_for(None, "v@x.co") is not None
