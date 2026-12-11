"""B4: exact browser origins (RFC 6454 serialisation: scheme://host[:port]). Pure; used by settings and the CSRF guard.

An origin here is never a pattern: no wildcard, no path, no query, no credentials. Comparison is on the normalised form
(lower-case scheme and host, default port removed), which is what a browser sends in the Origin header.
"""

from urllib.parse import urlsplit

_DEFAULT_PORTS = {"http": 80, "https": 443}
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def normalize_origin(value: str) -> str:
    """Return the canonical origin or raise ValueError for anything that is not exactly one origin."""
    raw = value.strip()
    if not raw or "*" in raw:
        raise ValueError(f"not an exact origin (wildcards are not allowed): {value!r}")
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise ValueError(f"origin must use http or https: {value!r}")
    if (
        parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in ("", "/")
        or raw.endswith("/")
    ):
        raise ValueError(f"origin must be scheme://host[:port] with nothing after it: {value!r}")
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError(f"origin has no host: {value!r}")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"origin has an invalid port: {value!r}") from exc
    if ":" in host:
        host = f"[{host}]"  # IPv6 literal keeps its brackets in an origin
    return (
        f"{scheme}://{host}"
        if port in (None, _DEFAULT_PORTS[scheme])
        else f"{scheme}://{host}:{port}"
    )


def is_loopback_http(origin: str) -> bool:
    """True for plain-HTTP origins on this machine only (the one case where a non-Secure cookie is acceptable)."""
    parts = urlsplit(origin)
    return parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK_HOSTS
