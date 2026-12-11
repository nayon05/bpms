"""Which address is the client: never believe a header the client could have written."""

import random

import pytest

from app.core.client_ip import parse_networks, resolve_client_ip

PROXIES = parse_networks(["10.0.0.0/8", "192.168.1.5", "fd00::/8"])


def test_without_trusted_proxies_the_peer_is_always_the_client_and_the_header_is_ignored():
    assert resolve_client_ip("203.0.113.7", None) == "203.0.113.7"
    assert resolve_client_ip("203.0.113.7", "1.2.3.4") == "203.0.113.7"
    assert resolve_client_ip("203.0.113.7", "1.2.3.4", ()) == "203.0.113.7"


def test_a_header_from_an_untrusted_peer_is_a_forgery_and_is_ignored():
    assert resolve_client_ip("203.0.113.7", "1.2.3.4", PROXIES) == "203.0.113.7"
    # 11.0.0.1 is next to, not inside, 10.0.0.0/8
    assert resolve_client_ip("11.0.0.1", "1.2.3.4", PROXIES) == "11.0.0.1"


def test_a_trusted_proxy_vouches_for_the_client_it_saw():
    assert resolve_client_ip("10.0.0.1", "203.0.113.9", PROXIES) == "203.0.113.9"
    assert resolve_client_ip("192.168.1.5", "203.0.113.9", PROXIES) == "203.0.113.9"
    assert resolve_client_ip("fd00::1", "2001:db8::9", PROXIES) == "2001:db8::9"


def test_a_spoofed_leftmost_entry_is_not_believed_only_the_rightmost_untrusted_one():
    # the client sent "X-Forwarded-For: 1.2.3.4"; our edge proxy appended the address it really saw
    assert resolve_client_ip("10.0.0.1", "1.2.3.4, 203.0.113.9", PROXIES) == "203.0.113.9"
    assert resolve_client_ip("10.0.0.1", "1.2.3.4, 203.0.113.9, 10.0.0.2", PROXIES) == "203.0.113.9"
    chain = "203.0.113.9, 10.0.0.3, 10.0.0.2"
    assert resolve_client_ip("10.0.0.1", chain, PROXIES) == "203.0.113.9"


def test_when_every_hop_is_a_trusted_proxy_the_original_address_is_used():
    assert resolve_client_ip("10.0.0.1", "10.5.5.5", PROXIES) == "10.5.5.5"
    assert resolve_client_ip("10.0.0.1", "10.5.5.5, 10.0.0.2", PROXIES) == "10.5.5.5"


@pytest.mark.parametrize(
    "header,expected",
    [
        ("garbage", "10.0.0.1"),
        ("203.0.113.9, garbage", "10.0.0.1"),
        ("203.0.113.9, 999.1.1.1", "10.0.0.1"),
        ("203.0.113.9, ", "203.0.113.9"),  # an empty trailing item is simply skipped
        (",,", "10.0.0.1"),
        ("   ", "10.0.0.1"),
    ],
)
def test_an_unparsable_header_is_never_guessed_at(header, expected):
    assert resolve_client_ip("10.0.0.1", header, PROXIES) == expected


def test_garbage_in_the_chain_falls_back_to_the_peer():
    assert resolve_client_ip("10.0.0.1", "203.0.113.9, garbage", PROXIES) == "10.0.0.1"
    assert resolve_client_ip("10.0.0.1", "garbage, 203.0.113.9", PROXIES) == "203.0.113.9"


def test_a_missing_or_invalid_peer_is_unknown():
    assert resolve_client_ip(None, "1.2.3.4", PROXIES) is None
    assert resolve_client_ip("not-an-ip", "1.2.3.4", PROXIES) is None
    assert resolve_client_ip("", None) is None


def test_ipv4_clients_on_a_dual_stack_socket_are_recognised_as_ipv4():
    # uvicorn on [::] reports an IPv4 peer as ::ffff:a.b.c.d; it must still match 10.0.0.0/8
    assert resolve_client_ip("::ffff:10.0.0.1", "203.0.113.9", PROXIES) == "203.0.113.9"
    assert resolve_client_ip("::ffff:203.0.113.7", "1.2.3.4", PROXIES) == "203.0.113.7"
    assert resolve_client_ip("10.0.0.1", "::ffff:203.0.113.9", PROXIES) == "203.0.113.9"


def test_ipv4_and_ipv6_ranges_do_not_match_each_other():
    nets = parse_networks(["10.0.0.0/8"])
    # an IPv6 peer is not inside 10.0.0.0/8
    assert resolve_client_ip("fd00::1", "1.2.3.4", nets) == "fd00::1"


def test_parse_networks_accepts_addresses_and_ranges_and_rejects_the_rest():
    assert len(parse_networks(["127.0.0.1", "::1", "10.0.0.0/8", " 172.16.0.0/12 "])) == 4
    assert parse_networks(["10.0.0.5/8"])[0].prefixlen == 8  # host bits tolerated
    assert parse_networks([]) == ()
    for bad in ["0.0.0.0/0", "::/0", "not-an-ip", "10.0.0.0/33", "", "10.0.0.1, 10.0.0.2"]:
        with pytest.raises(ValueError):
            parse_networks([bad])


def test_the_result_is_always_the_peer_or_an_address_in_the_header_never_anything_else():
    rng = random.Random(7)
    pool = [
        "10.0.0.1",
        "10.0.0.2",
        "203.0.113.9",
        "198.51.100.4",
        "1.2.3.4",
        "garbage",
        "fd00::7",
        "2001:db8::1",
    ]
    for _ in range(500):
        peer = rng.choice(pool[:4] + ["8.8.8.8"])
        header = ", ".join(rng.choice(pool) for _ in range(rng.randint(0, 4)))
        got = resolve_client_ip(peer, header or None, PROXIES)
        allowed = {peer, *(x.strip() for x in header.split(",") if x.strip())}
        assert got in allowed or got == peer, (peer, header, got)
        if peer not in ("10.0.0.1", "10.0.0.2"):  # untrusted peer: header never believed
            assert got == peer
