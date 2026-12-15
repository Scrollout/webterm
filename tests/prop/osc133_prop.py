"""Property suite: terminal escape-sequence parsing (spec 001, T043, FR-014).

Entry point (existing, unchanged): `app.osc133.Osc133Scanner.feed(data, pos)` and
`snapshot()`. The guardrail reads `snapshot()` to decide whether a command line is
known, so a chunk split must never change what it reports.
"""
import os
import sys
import tempfile

os.environ.setdefault("WEBTERM_DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "gateway"))
sys.path.insert(0, os.path.dirname(__file__))

from hypothesis import example, given, strategies as st  # noqa: E402

from _profiles import run_all  # noqa: E402
from app import osc133  # noqa: E402

# OSC 133 marks with both terminators (BEL and ST), plus near misses and noise.
PIECES = st.one_of(
    st.sampled_from([b"\x1b]133;A\x07", b"\x1b]133;B\x07", b"\x1b]133;C\x07", b"\x1b]133;D;0\x07",
                     b"\x1b]133;D;1\x1b\\", b"\x1b]133;A\x1b\\", b"\x1b]133;", b"\x1b]13", b"\x1b]0;title\x07",
                     b"\x1b[?1049h", b"\x1b[?1049l", b"\x9d133;B\x9c", b"\x1b", b"\x07", b"\x1b\\"]),
    st.binary(max_size=40))
STREAMS = st.lists(PIECES, max_size=40).map(b"".join)


def state(s):
    return (s.snapshot(), s.last_exit, s.alt, s.alt_unknown)


@given(STREAMS, st.lists(st.integers(0, 4000), max_size=12))
@example(b"\x1b]133;B\x07ls\x1b]133;C\x07", [3, 4, 5])
@example(b"\x1b]133;D;0\x1b\\", [9, 10])
def prop_chunk_splits_do_not_change_the_result(stream, cuts):
    """Feeding a stream whole or in any chunk split gives the same snapshot and exit code."""
    whole = osc133.Osc133Scanner()
    whole.feed(stream, 0)
    parts = osc133.Osc133Scanner()
    bounds = sorted({0, len(stream), *(c % (len(stream) + 1) for c in cuts)})
    for a, b in zip(bounds, bounds[1:]):
        parts.feed(stream[a:b], a)
    assert state(parts) == state(whole), (state(parts), state(whole))


@given(st.binary(max_size=20000), st.integers(0, 2**40))
def prop_feed_never_raises(data, pos):
    """Any bytes at any absolute offset are parsed without an exception."""
    s = osc133.Osc133Scanner()
    s.feed(data, pos)
    snap = s.snapshot()
    assert set(snap) == {"integrated", "last"} and snap["last"] in (None, "A", "B", "C", "D")


@given(STREAMS)
def prop_gap_forgets_the_last_mark(stream):
    """After `gap()` the last mark is unknown (fail closed), whatever came before."""
    s = osc133.Osc133Scanner()
    s.feed(stream, 0)
    s.gap()
    assert s.snapshot()["last"] is None


run_all(globals())
