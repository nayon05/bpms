"""Brute-force protection for sign-in (PURE: no framework, no settings).

Only FAILED guesses use up the budget. Counting successes too would lock out honest users: five
sign-ins from two devices, or a whole office behind one shared address signing in at shift start,
would trip the limit with no attacker anywhere. A success clears that account's own counter, but
never the address's: signing in to your own account must not wipe the record of guesses made
against other accounts from the same address.
"""
from __future__ import annotations

from app.core.rate_limit import SlidingWindowLimiter


class LoginThrottle:
    def __init__(self, per_pair: SlidingWindowLimiter, per_ip: SlidingWindowLimiter) -> None:
        self._per_pair = per_pair      # failures for one (address, email)
        self._per_ip = per_ip          # failures from one address, across all emails

    @staticmethod
    def _keys(ip: str | None, email: str) -> tuple[str, str]:
        address = ip or "unknown"
        return f"{address}|{email.strip().lower()}", address

    def blocked_for(self, ip: str | None, email: str) -> float | None:
        """Seconds until another attempt is allowed, or None. Records nothing, so asking is free."""
        pair_key, ip_key = self._keys(ip, email)
        waits = []
        for limiter, key in ((self._per_pair, pair_key), (self._per_ip, ip_key)):
            ok, retry = limiter.check(key)
            if not ok:
                waits.append(retry)
        return max(waits) if waits else None

    def record_failure(self, ip: str | None, email: str) -> None:
        pair_key, ip_key = self._keys(ip, email)
        self._per_pair.record(pair_key)
        self._per_ip.record(ip_key)

    def record_success(self, ip: str | None, email: str) -> None:
        pair_key, _ = self._keys(ip, email)
        self._per_pair.reset(pair_key)
