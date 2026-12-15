"""Property suite: forward target and host validation, SSRF (spec 001, T038, FR-014).

Entry points (existing, unchanged): `app.netnames.valid_host`, `parse_ip`, `classify_ip`,
`target_refused`. Blocked classes for any saved target: metadata, link_local,
unspecified, multicast, broadcast (netnames._ALWAYS); loopback too on a direct dial.
"""
import ipaddress
import os
import sys
import tempfile

os.environ.setdefault("WEBTERM_DATA_DIR", tempfile.mkdtemp())
os.environ.pop("WEBTERM_ALLOW_LOOPBACK_TARGETS", None)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "gateway"))
sys.path.insert(0, os.path.dirname(__file__))

from hypothesis import example, given, strategies as st  # noqa: E402

from _profiles import run_all  # noqa: E402
from app import netnames  # noqa: E402

BLOCKED_V4 = [ipaddress.ip_network(n) for n in
              ("169.254.0.0/16", "0.0.0.0/8", "224.0.0.0/4", "255.255.255.255/32")]
LOOP_V4 = ipaddress.ip_network("127.0.0.0/8")


def v4_in(net):
    return st.integers(int(net.network_address), int(net.broadcast_address)).map(ipaddress.IPv4Address)


BLOCKED = st.one_of(*[v4_in(n) for n in BLOCKED_V4])


def forms(ip4: ipaddress.IPv4Address):
    """Spellings that reach the same IPv4 address: canonical, mapped, NAT64, 6to4, inet_aton."""
    n = int(ip4)
    return [str(ip4), "::ffff:%s" % ip4, str(ipaddress.IPv6Address((0xFFFF << 32) | n)),
            str(ipaddress.IPv6Address((0x64FF9B << 96) | n)),
            str(ipaddress.IPv6Address((0x2002 << 112) | (n << 80))),
            "[%s]" % ipaddress.IPv6Address((0xFFFF << 32) | n),
            str(n), hex(n), ".".join("0%o" % b for b in ip4.packed)]


@given(BLOCKED, st.integers(0, 8), st.booleans())
@example(ipaddress.IPv4Address("169.254.169.254"), 0, False)
def prop_blocked_ranges_are_refused_in_every_spelling(ip4, which, direct):
    """Link-local, metadata, this-network, multicast and broadcast are refused in every spelling."""
    form = forms(ip4)[which]
    assert netnames.target_refused(form, direct=direct), form


@given(v4_in(LOOP_V4), st.integers(0, 8))
def prop_loopback_refused_on_direct_dial(ip4, which):
    """Loopback in any spelling is refused on a direct dial from the gateway."""
    form = forms(ip4)[which]
    assert netnames.target_refused(form, direct=True), form


@given(st.one_of(st.ip_addresses(v=4), st.ip_addresses(v=6)))
def prop_parse_ip_round_trips_canonical_forms(ip):
    """`parse_ip` of a canonical address gives the same address, flagged canonical."""
    got, noncanonical = netnames.parse_ip(str(ip))
    assert got == ip and noncanonical is False


@given(st.one_of(st.ip_addresses(v=4), st.ip_addresses(v=6)))
def prop_classify_agrees_with_target_refused(ip):
    """An address whose class is always blocked is refused; classify never raises."""
    cls = netnames.classify_ip(ip)
    assert cls in ("", "metadata", "link_local", "unspecified", "multicast", "broadcast", "loopback")
    if cls in ("metadata", "link_local", "unspecified", "multicast", "broadcast"):
        assert netnames.target_refused(str(ip)), (str(ip), cls)


@given(st.text(max_size=300))
@example("-oProxyCommand=id")
@example("::1%a@evil.example")
@example("host\nProxyCommand x")
def prop_valid_host_refuses_option_and_injection_shapes(h):
    """`valid_host` never raises; an accepted host has no leading dash, space, control, `%` or `@`."""
    ok = netnames.valid_host(h)
    assert isinstance(ok, bool)
    if ok:
        assert not h.startswith("-") and "%" not in h and "@" not in h
        assert not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in h)
        assert len(h) <= 253


@given(st.text(max_size=120))
def prop_target_refused_never_raises(h):
    """`target_refused` returns a string reason or '' for any text, never an exception."""
    assert isinstance(netnames.target_refused(h), str)
    assert isinstance(netnames.target_refused(h, direct=True), str)


run_all(globals())
