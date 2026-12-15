#!/usr/bin/env python3
"""Active WebSocket probes for DAST (spec 001, R7, SC-003).

ZAP scans WebSockets passively only. This script probes every WebSocket route in
.qa/dast/routes.json, in the helper container, against the built-in app only.

Standard library only, on a raw socket: a WebSocket library refuses to send the
malformed frames this test needs (and the stdlib is preferred, Constitution IV).

Per route:
- unauth:   upgrade with no cookie            → must be refused (no 101);
- origin:   Viewer cookie, foreign Origin     → must be refused;
- foreign:  Viewer cookie, the Owner's object → must be refused;
- oversize: a frame announcing 64 MiB          → the server must close, and stay up;
- malformed: reserved bits and a bad opcode    → the server must close, and stay up.
The frame probes need an accepted connection. If the route refuses every
upgrade we can make (no live session or share), the probe is recorded as
`refused-before-frames`, which is the safe outcome.

Writes .qa/dast/ws.jsonl and .qa/dast/ws-summary.json. Prints counts only.
usage: dast_ws.py <base-url>
Exit: 0 every probe safe · 1 any unsafe probe · 2 bad target or no seed.
"""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dast_seed as ds  # noqa: E402

OUT = ds.OUT
TIMEOUT = 5.0


def upgrade(base: str, path: str, cookie: str = "", origin: str = ""):
    """Open a socket and send a WebSocket upgrade. Return (socket, HTTP status)."""
    u = urllib.parse.urlsplit(base)
    s = socket.create_connection((u.hostname, u.port or 80), timeout=TIMEOUT)
    key = base64.b64encode(os.urandom(16)).decode()
    lines = [f"GET {path} HTTP/1.1", f"Host: {u.netloc}", "Upgrade: websocket",
             "Connection: Upgrade", f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13",
             "User-Agent: qa-dast"]
    if origin:
        lines.append(f"Origin: {origin}")
    if cookie:
        lines.append(f"Cookie: {ds.COOKIE}={cookie}")
    s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    head = b""
    while b"\r\n\r\n" not in head and len(head) < 65536:
        chunk = s.recv(4096)
        if not chunk:
            break
        head += chunk
    try:
        status = int(head.split(b" ", 2)[1])
    except (IndexError, ValueError):
        status = 0
    return s, status


def server_closes(s: socket.socket) -> bool:
    """True if the server closes (close frame or EOF) within the timeout."""
    end = time.time() + TIMEOUT
    try:
        while time.time() < end:
            data = s.recv(65536)
            if not data:
                return True
            if data[0] & 0x0F == 0x8:          # close frame
                return True
    except ConnectionError:
        return True                             # reset by the server counts as closed
    except OSError:
        return False                            # timeout: the server kept it open
    return False


def frame_oversize() -> bytes:
    # FIN + binary, masked, 64-bit length = 64 MiB, followed by only a few bytes
    return bytes([0x82, 0x80 | 127]) + struct.pack(">Q", 64 << 20) + os.urandom(4) + b"x" * 16


def frame_malformed() -> bytes:
    # RSV1..3 set and reserved opcode 0x3, masked, 4-byte payload
    return bytes([0xF3, 0x84]) + os.urandom(4) + b"abcd"


def healthy(base: str) -> bool:
    st, _, _ = ds.Client(base).call("GET", "/healthz", cookie=False)
    return st == 200


def main(argv) -> int:
    if not argv:
        print("usage: dast_ws.py <base-url>", file=sys.stderr)
        return 2
    base = ds.check_target(argv[0])
    try:
        seed = ds.load()
        routes = json.loads((OUT / "routes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("dast_ws: run openapi.py and dast_seed.py first", file=sys.stderr)
        return 2
    ids = seed["ids"]
    vcookie = seed["accounts"]["viewer"]["cookie"]
    recs = []

    def path_for(tmpl: str) -> str:
        p = tmpl.replace("{sid}", ids.get("session") or ids["unknown_session"])
        return p.replace("{token}", "qa" + ids["unknown_session"])

    for r in routes["ws"]:
        tmpl = r["path"]
        path = path_for(tmpl)
        results = {}
        for probe, cookie, origin in (("unauth", "", base), ("origin", vcookie, "http://evil.invalid"),
                                      ("foreign", vcookie, base)):
            try:
                s, st = upgrade(base, path, cookie, origin)
                s.close()
            except OSError:
                st = 0
            results[probe] = st
            # /agent/ws authenticates the agent, not a browser: a cookie or Origin grants nothing
            safe = st != 101
            recs.append({"route": tmpl, "probe": probe, "got": st, "safe": safe})
        accepting = (("", base), (vcookie, base))
        for probe, frame in (("oversize", frame_oversize()), ("malformed", frame_malformed())):
            outcome, safe = "refused-before-frames", True
            for cookie, origin in accepting:
                try:
                    s, st = upgrade(base, path, cookie, origin)
                except OSError:
                    continue
                if st != 101:
                    s.close()
                    continue
                try:
                    s.sendall(frame)
                    closed = server_closes(s)
                finally:
                    s.close()
                up = healthy(base)
                outcome = "closed" if closed and up else ("kept-open" if up else "server-down")
                safe = closed and up
                break
            recs.append({"route": tmpl, "probe": probe, "got": outcome, "safe": safe})

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "ws.jsonl", "w", encoding="utf-8") as f:
        for x in recs:
            f.write(json.dumps(x) + "\n")
    routes_probed = len({x["route"] for x in recs})
    unsafe = sum(1 for x in recs if not x["safe"])
    summary = {"routes": len(routes["ws"]), "routes_probed": routes_probed,
               "ws_pct": round(100.0 * routes_probed / len(routes["ws"]), 2) if routes["ws"] else 100.0,
               "probes": len(recs), "unsafe": unsafe}
    (OUT / "ws-summary.json").write_text(json.dumps(summary), encoding="utf-8")
    print(f"dast_ws: {routes_probed}/{len(routes['ws'])} routes · {len(recs)} probes · {unsafe} unsafe")
    return 1 if unsafe else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
