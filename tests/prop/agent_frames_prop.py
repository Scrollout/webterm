"""Property suite: agent protocol frame decoding (spec 001, T039, FR-014).

`agent/ptyd.py` is imported read-only, as tests/agent_hardening_test.py does.
Entry points chosen (existing, unchanged):
- `ptyd.WSClient.recv_message`: the agent's own WebSocket frame reader, fed from an
  in-memory socket. Documented refusal: `ptyd.WSError`.
- `ptyd.WSClient.send_message`: the encoder, for the round trip.
- `ptyd.Agent._handle_payload`: the dispatcher of gateway frames (J ctrl, D data,
  F forward or serial, W upload), called with a minimal recording `self`.
- `ptyd.parse_history_probe` and `ptyd.encode_history`.
"""
import base64
import os
import sys
import tempfile
import threading
import zlib

os.environ.setdefault("WEBTERM_DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "agent"))
sys.path.insert(0, os.path.dirname(__file__))

from hypothesis import example, given, strategies as st  # noqa: E402

from _profiles import outcome, run_all  # noqa: E402
import ptyd  # noqa: E402


class MemSock:
    """A socket stand-in: recv() serves the given bytes in chunks, sendall() records."""

    def __init__(self, data=b"", chunk=7):
        self.data, self.chunk, self.sent = data, chunk, b""

    def recv(self, n):
        out, self.data = self.data[:min(n, self.chunk)], self.data[min(n, self.chunk):]
        return out

    def sendall(self, b):
        self.sent += b


def client(data=b"", chunk=7):
    c = ptyd.WSClient.__new__(ptyd.WSClient)
    c.sock = MemSock(data, max(1, chunk))
    c._recv_buf = b""
    c._send_lock = threading.Lock()
    return c


@given(st.binary(max_size=4096), st.integers(1, 64))
@example(b"\x81\x7f" + b"\xff" * 8, 3)
@example(b"\x01\x05hello" * 10, 2)
def prop_recv_message_never_crashes_on_arbitrary_bytes(data, chunk):
    """Arbitrary bytes give a message or a documented WSError; nothing else escapes."""
    c = client(data, chunk)
    kind, value = outcome(c.recv_message, (ptyd.WSError,))
    if kind == "ok":
        opcode, payload = value
        assert opcode in (None, 0x1, 0x2) and isinstance(payload, bytes)


@given(st.binary(max_size=70000), st.sampled_from([0x1, 0x2]), st.integers(1, 9000))
@example(b"x" * 125, 0x2, 1)
@example(b"x" * 126, 0x2, 1)
@example(b"x" * 65536, 0x2, 4096)
def prop_send_then_recv_round_trips(payload, opcode, chunk):
    """A frame from `send_message` (masked, any length band) decodes to the same payload."""
    tx = client()
    tx.send_message(payload, opcode=opcode)
    rx = client(tx.sock.sent, chunk)
    assert rx.recv_message() == (opcode, payload)


class Recorder:
    """A minimal `self` for Agent._handle_payload: every sink records its call."""

    def __init__(self):
        self.calls, self.serials = [], {}

    def handle_ctrl(self, msg):
        self.calls.append(("ctrl", msg))

    def write_input(self, sid, data):
        self.calls.append(("data", sid, data))

    def fwd_write(self, stream, data):
        self.calls.append(("fwd", stream, data))

    def serial_write(self, stream, data):
        self.calls.append(("serial", stream, data))

    def _handle_fs_write_bin(self, body):
        self.calls.append(("fswrite", body))


@given(st.one_of(st.binary(max_size=600),
                 st.builds(lambda t, b: t + b, st.sampled_from([b"J", b"D", b"F", b"W"]),
                           st.binary(max_size=600)),
                 st.builds(lambda j: b"J" + j.encode("utf-8", "surrogatepass"),
                           st.sampled_from(['42', '[]', '"x"', 'null', '{"op":1}', '{', '{}']))))
@example(b"J\xff\xfe")
@example(b"J[]")
def prop_handle_payload_never_crashes(item):
    """Any gateway frame is dispatched or logged and skipped; it never raises (agent stays up)."""
    rec = Recorder()
    ptyd.Agent._handle_payload(rec, item)
    for call in rec.calls:
        if call[0] == "ctrl":
            assert isinstance(call[1], dict)


@given(st.binary(max_size=80), st.text(max_size=40))
@example(b"10 1 %3 0", "")
@example(b"10 1 %3; 0", "")
def prop_parse_history_probe_is_strict(raw, extra):
    """The tmux probe parser returns None or a strict (int, int, '%<digits>', bool) tuple."""
    for out in (raw, (raw.decode("latin-1") + extra).encode("utf-8", "replace")):
        got = ptyd.parse_history_probe(out)
        if got is not None:
            hsize, panes, pane_id, zoomed = got
            assert isinstance(hsize, int) and isinstance(panes, int) and isinstance(zoomed, bool)
            assert pane_id[0] == "%" and pane_id[1:].isdigit()


@given(st.binary(max_size=20000), st.integers(8, 4000))
def prop_encode_history_round_trips_within_cap(data, cap):
    """`encode_history` output decodes to the kept bytes, fits the cap, and keeps the newest tail."""
    z, kept, truncated = ptyd.encode_history(data, max_reply=cap)
    assert len(z) <= cap or not kept
    assert zlib.decompress(base64.b64decode(z)) == kept
    assert data.endswith(kept)
    assert truncated == (kept != data)


run_all(globals())
