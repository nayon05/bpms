"""Which address is the real client? (PURE: standard library only.)

Behind a reverse proxy the TCP peer is the proxy, so every request would look like it came from
one address: the per-IP login limit would be shared by all users and the audit log would record
the proxy. `X-Forwarded-For` fixes that only if it is believed ONLY when it was added by a proxy
we trust; any client can send the header itself.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_networks(values: Iterable[str]) -> tuple[Network, ...]:
    """Trusted proxy addresses or CIDR ranges. Rejects garbage and the 'trust everyone' ranges."""
    out: list[Network] = []
    for raw in values:
        text = raw.strip()
        try:
            net = ipaddress.ip_network(text, strict=False)
        except ValueError as exc:
            raise ValueError(f"not an IP address or network: {raw!r}") from exc
        if net.prefixlen == 0:
            raise ValueError(f"{raw!r} trusts every address; list your proxies explicitly")
        out.append(net)
    return tuple(out)


Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def _parse(value: str | None) -> Address | None:
    """An address; IPv4-mapped IPv6 (::ffff:a.b.c.d, from a dual-stack socket) becomes IPv4."""
    try:
        addr = ipaddress.ip_address(value.strip()) if value else None
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def _trusted(addr: Address, nets: tuple[Network, ...]) -> bool:
    """True when the address belongs to one of the trusted proxy networks."""
    return any(addr in net for net in nets if net.version == addr.version)


def resolve_client_ip(
    peer: str | None,
    forwarded_for: str | None,
    trusted: tuple[Network, ...] = (),
) -> str | None:
    """The address to rate-limit and to record: the peer unless a trusted proxy vouches otherwise.

    The header is read from the right (the proxy nearest to us appended it): skip addresses that
    are themselves trusted proxies; the first other address is the client. Anything unparsable on
    the way cannot be trusted, so the peer is returned instead of guessing.
    """
    peer_ip = _parse(peer)
    if peer_ip is None:
        return None
    if not trusted or not forwarded_for or not _trusted(peer_ip, trusted):
        return str(peer_ip)
    chain = [item.strip() for item in forwarded_for.split(",") if item.strip()]
    first_seen = None
    for item in reversed(chain):
        addr = _parse(item)
        if addr is None:
            return str(peer_ip)
        first_seen = addr
        if not _trusted(addr, trusted):
            return str(addr)
    # every hop is a trusted proxy (an internal client): the original, left-most address
    return str(first_seen) if first_seen is not None else str(peer_ip)
