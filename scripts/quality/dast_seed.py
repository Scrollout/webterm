#!/usr/bin/env python3
"""Seed the disposable DAST instance with two real accounts (spec 001, R7, FR-009, FR-012).

Runs in the helper container on the internal `qa-dast` network, against the
built-in app container only. Standard library only.

What it creates, through the public API, as a browser would:
- the Owner, with the setup token, then TOTP (secret from the API, codes local);
- a Viewer bound to folder `qa-viewer`, created by the Owner, then TOTP;
- as Owner: two agent-type hosts (records, no live connection): one in the
  Viewer's folder and one in `qa-owner`, which the Viewer must not see; a snippet
  and an automation token, with their ids;
- a step-up window per account on that host (TOTP or a recovery code).

The session and share objects need a live agent. They are recorded as deferred
targets (see tests/fixtures/quality/deferred-targets.json), and the probes use a
random unknown session id instead, which must also return 404.

Writes .qa/dast/seed.json (mode 0600): cookies, ids, TOTP secrets, unused
recovery codes, the step-up TTL. Prints counts and ids only, never a secret.

usage:
  dast_seed.py <base-url>            seed a fresh instance
  dast_seed.py <base-url> --renew    refresh both step-up windows (full TTL)
Exit: 0 ok · 1 the API refused a step · 2 bad target or environment.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.cookies
import json
import os
import secrets
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get("QA_DAST_DIR", ROOT / ".qa" / "dast"))
SEED = OUT / "seed.json"
# FR-012: the scan has exactly one allowed target, the app container on qa-dast.
ALLOWED_TARGETS = ("http://app:8000",)
SETUP_TOKEN = os.environ.get("QA_SETUP_TOKEN", "ci-e2e-token")
# security.STEPUP_WINDOW: idle timeout of a step-up window (sliding, 1 h hard cap).
STEPUP_TTL = int(os.environ.get("QA_STEPUP_TTL", "300"))
VIEWER_FOLDER = "qa-viewer"
OWNER_FOLDER = "qa-owner"
COOKIE = "wt_session"   # security.COOKIE_NAME for an http:// PUBLIC_URL


class SeedError(Exception):
    pass


def check_target(base: str) -> str:
    base = base.rstrip("/")
    extra = tuple(t for t in os.environ.get("QA_DAST_EXTRA_TARGET", "").split() if t)
    if base not in ALLOWED_TARGETS + extra:
        print("dast: refused: the only allowed target is the built-in app container "
              "(FR-012)", file=sys.stderr)
        sys.exit(2)
    return base


# ── HTTP (stdlib) ──────────────────────────────────────────────────────────────────────────
class Client:
    """One account's cookie jar against one base URL. Sends Origin (csrf_guard)."""

    def __init__(self, base: str, cookie: str = ""):
        self.base = base
        self.cookie = cookie

    def call(self, method: str, path: str, body=None, raw: bytes = None, headers=None,
             cookie: bool = True, timeout: float = 20.0):
        """Return (status, json-or-None, headers). Never raises on HTTP status."""
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        h = {"Origin": self.base, "Accept": "application/json", "User-Agent": "qa-dast"}
        if data is not None and raw is None:
            h["Content-Type"] = "application/json"
        if cookie and self.cookie:
            h["Cookie"] = f"{COOKIE}={self.cookie}"
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, hdrs, text = r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            status, hdrs, text = e.code, e.headers, e.read()
        self._take_cookie(hdrs)
        try:
            j = json.loads(text) if text else None
        except ValueError:
            j = None
        return status, j, hdrs

    def _take_cookie(self, hdrs):
        for v in hdrs.get_all("Set-Cookie") or []:
            c = http.cookies.SimpleCookie()
            try:
                c.load(v)
            except http.cookies.CookieError:
                continue
            for name, m in c.items():
                if name.endswith("wt_session") and m.value:
                    self.cookie = m.value

    def ok(self, method, path, body=None, what=""):
        s, j, _ = self.call(method, path, body)
        if not 200 <= s < 300:
            code = (j or {}).get("code") or (j or {}).get("detail", {}) if isinstance(j, dict) else ""
            raise SeedError(f"{what or path}: HTTP {s} {code if isinstance(code, str) else ''}".strip())
        return j or {}


# ── TOTP (RFC 6238, as gateway/app/totp.py: SHA-1, 6 digits, 30 s) ────────────────────────
def totp_code(secret_b32: str, counter: int) -> str:
    key = base64.b32decode(secret_b32.upper() + "=" * (-len(secret_b32) % 8))
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = mac[-1] & 0x0F
    return "%06d" % ((struct.unpack(">I", mac[o:o + 4])[0] & 0x7FFFFFFF) % 1000000)


def fresh_code(acct: dict) -> str:
    """A TOTP code from a counter this account has not used yet (the API refuses replays)."""
    while True:
        c = int(time.time() // 30)
        if c > acct.get("totp_counter", -1):
            acct["totp_counter"] = c
            return totp_code(acct["totp_secret"], c)
        time.sleep(max(0.5, 30 - time.time() % 30 + 0.5))


def second_factor(acct: dict) -> str:
    """A recovery code while any is left (no wait), else a fresh TOTP code."""
    if acct.get("recovery"):
        return acct["recovery"].pop()
    return fresh_code(acct)


# ── steps ─────────────────────────────────────────────────────────────────────────────────
def enrol_totp(cl: Client, acct: dict) -> None:
    j = cl.ok("POST", "/api/totp/setup", {"current_password": acct["password"]}, "totp setup")
    acct["totp_secret"] = j["secret"]
    j = cl.ok("POST", "/api/totp/activate",
              {"current_password": acct["password"], "code": fresh_code(acct)}, "totp activate")
    acct["recovery"] = list(j.get("recovery_codes") or [])


def stepup(cl: Client, acct: dict, host_id: int) -> None:
    cl.ok("POST", f"/api/hosts/{host_id}/stepup", {"stepup_totp": fresh_code(acct)},
          "step-up")
    acct["stepup_at"] = time.time()


def seed(base: str) -> dict:
    stamp = secrets.token_hex(3)
    owner = {"email": f"qa-owner-{stamp}@qa.invalid", "password": "qa-" + secrets.token_urlsafe(18)}
    viewer = {"email": f"qa-viewer-{stamp}@qa.invalid", "password": "qa-" + secrets.token_urlsafe(18)}
    oc = Client(base)
    oc.ok("POST", "/api/setup", {"email": owner["email"], "password": owner["password"],
                                 "setup_token": SETUP_TOKEN}, "setup")
    if not oc.cookie:
        raise SeedError("setup: no session cookie")
    enrol_totp(oc, owner)

    oc.ok("POST", "/api/users", {"email": viewer["email"], "password": viewer["password"],
                                 "current_password": owner["password"],
                                 "totp_code": second_factor(owner),
                                 "role": "viewer", "scope_kind": "folder",
                                 "scope_value": VIEWER_FOLDER}, "create viewer")
    vc = Client(base)
    vc.ok("POST", "/api/login", {"email": viewer["email"], "password": viewer["password"]},
          "viewer login")
    if not vc.cookie:
        raise SeedError("viewer login: no session cookie")
    enrol_totp(vc, viewer)

    ids = {}
    # host: the Owner's host, in a folder the Viewer can't see (BOLA target, must 404);
    # viewer_host: in the Viewer's folder (visible; missing permissions must 403).
    j = oc.ok("POST", "/api/hosts", {"name": "qa-owner-" + stamp, "folder": OWNER_FOLDER,
                                     "connection_type": "agent"}, "create host")
    ids["host"] = int(j["id"])
    ids["host_name"] = "qa-owner-" + stamp
    j = oc.ok("POST", "/api/hosts", {"name": "qa-shared-" + stamp, "folder": VIEWER_FOLDER,
                                     "connection_type": "agent"}, "create viewer host")
    ids["viewer_host"] = int(j["id"])
    j = oc.ok("POST", "/api/snippets", {"title": "qa-snippet-" + stamp, "body": "true"},
              "create snippet")
    ids["snippet"] = int(j["id"])
    s, j, _ = oc.call("POST", "/api/tokens", {"name": "qa-token-" + stamp, "scopes": ["read"],
                                              "days": 1, "current_password": owner["password"],
                                              "totp_code": second_factor(owner)})
    if 200 <= s < 300 and isinstance(j, dict) and isinstance(j.get("token"), str):
        owner["api_token"] = j["token"]
        mine = [t for t in j.get("tokens") or [] if t.get("name") == "qa-token-" + stamp]
        ids["token"] = int(mine[0]["id"]) if mine and mine[0].get("id") else None
    else:
        raise SeedError(f"create token: HTTP {s}")
    # Session: needs an online agent on the host. Try once; a refusal is expected here.
    s, j, _ = oc.call("POST", f"/api/hosts/{ids['host']}/sessions", {"title": "qa"})
    ids["session"] = (j or {}).get("id") if 200 <= s < 300 and isinstance(j, dict) else None
    ids["session_deferred"] = ids["session"] is None
    ids["unknown_session"] = secrets.token_hex(16)

    stepup(oc, owner, ids["host"])
    stepup(vc, viewer, ids["viewer_host"])
    owner["cookie"], viewer["cookie"] = oc.cookie, vc.cookie
    return {"v": 1, "base": base, "stepup_ttl": STEPUP_TTL, "ids": ids,
            "accounts": {"owner": owner, "viewer": viewer}, "created": time.time()}


def renew(data: dict) -> dict:
    base = data["base"]
    for name, host in (("owner", "host"), ("viewer", "viewer_host")):
        acct = data["accounts"][name]
        stepup(Client(base, acct["cookie"]), acct, data["ids"][host])
    return data


def write(data: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = SEED.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, SEED)


def load() -> dict:
    return json.loads(SEED.read_text(encoding="utf-8"))


def main(argv) -> int:
    if not argv or argv[0].startswith("-"):
        print("usage: dast_seed.py <base-url> [--renew]", file=sys.stderr)
        return 2
    base = check_target(argv[0])
    try:
        if "--renew" in argv:
            data = renew(load())
            write(data)
            print("dast_seed: step-up renewed for 2 accounts")
            return 0
        data = seed(base)
        write(data)
    except (SeedError, KeyError, ValueError, OSError) as e:
        # the message names the step and the HTTP status only, never a body or secret
        print(f"dast_seed: failed: {e}", file=sys.stderr)
        return 1
    ids = data["ids"]
    print(f"dast_seed: 2 accounts, hosts {ids['host']}+{ids['viewer_host']}, snippet {ids['snippet']}, "
          f"token {'yes' if ids.get('token') else 'no'}, "
          f"session {'deferred' if ids['session_deferred'] else 'yes'}, ttl {STEPUP_TTL}s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
