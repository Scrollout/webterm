#!/usr/bin/env python3
"""Cross-account authorization probes for DAST (spec 001, R7, FR-009, SC-003).

Runs after dast_seed.py, in the helper container, against the built-in app only.
Standard library only. Three probe kinds (OWASP API1, API3, API5):

- bola / bfla: every route the Viewer's role does not permit is replayed as the
  Viewer, with the Owner's object ids. Host-scoped routes (bola) must answer 404,
  the same as for a host that does not exist (no existence oracle). Global routes
  (bfla) must not answer 2xx.
- bopla-assign: requests carry extra fields (`role`, `owner_id`, `is_admin`,
  `created_by_id`). The Viewer's permissions and the Owner's snippet must not change.
- bopla-expose: Viewer GET responses must not carry secret-class field names.

Writes .qa/dast/authz.jsonl ({kind, route, method, account, expected, got,
severity}) and .qa/dast/authz-summary.json (counts). Prints counts only.

usage: dast_authz.py <base-url>
Exit: 0 no high finding · 1 any high finding · 2 bad target or no seed.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dast_seed as ds  # noqa: E402

OUT = ds.OUT
# Lockout safety (R7): never replay login, step-up, passkey or logout routes.
SKIP = re.compile(r"^/api/(login|stepup|webauthn|logout|setup)")
SECRET_KEYS = {"password", "password_hash", "current_password", "totp_secret",
               "totp_secret_encrypted", "token_hash", "private_key", "secret", "api_key",
               "recovery_codes", "credential", "passphrase", "client_secret", "key_pem"}
UNKNOWN_HOST = 987654
ESCALATION = {"role": "owner", "role_id": 1, "owner_id": 1, "is_admin": True,
              "created_by_id": 0, "scope_kind": "all"}


def fill(path: str, ids: dict, host=None) -> str:
    """Put ids into a path template. `host` picks the host id (default: the Owner's)."""
    def rep(m):
        p = m.group(1)
        if p == "host_id":
            return str(ids["host"] if host is None else host)
        if p == "sid":
            return ids.get("session") or ids["unknown_session"]
        if p == "tid":
            return str(ids.get("token") or 1)
        return "1"              # uid 1 is the Owner; other ids: the first object
    return re.sub(r"\{(\w+)\}", rep, path)


def _raw(cl, path):
    """GET a path and return (status, body text) for a plain substring check."""
    import urllib.error
    import urllib.request
    h = {"Origin": cl.base, "Cookie": f"{ds.COOKIE}={cl.cookie}", "User-Agent": "qa-dast"}
    try:
        with urllib.request.urlopen(urllib.request.Request(cl.base + path, headers=h), timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def find_secret_keys(obj, found=None, depth=0):
    found = set() if found is None else found
    if depth > 12:
        return found
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and k.lower() in SECRET_KEYS and v not in (None, "", False, [], {}):
                if not isinstance(v, bool):
                    found.add(k.lower())
            find_secret_keys(v, found, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:200]:
            find_secret_keys(v, found, depth + 1)
    return found


def main(argv) -> int:
    if not argv:
        print("usage: dast_authz.py <base-url>", file=sys.stderr)
        return 2
    base = ds.check_target(argv[0])
    try:
        seed = ds.load()
        routes = json.loads((OUT / "routes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("dast_authz: run openapi.py and dast_seed.py first", file=sys.stderr)
        return 2
    ids = seed["ids"]
    owner = ds.Client(base, seed["accounts"]["owner"]["cookie"])
    viewer = ds.Client(base, seed["accounts"]["viewer"]["cookie"])
    vperms = set(routes["roles"].get("viewer", []))
    recs = []

    def rec(kind, route, method, expected, got, severity):
        recs.append({"kind": kind, "route": route, "method": method, "account": "viewer",
                     "expected": expected, "got": got, "severity": severity})

    # ── bola / bfla ───────────────────────────────────────────────────────────────────────
    # bola: the Owner's host is in a folder the Viewer can't see. EVERY host route must answer
    #   exactly as for a host that does not exist (404, same code): no data, no existence oracle.
    # bfla: on the host the Viewer CAN see, a permission it lacks must be refused (403), and a
    #   global permission it lacks too. List routes (scope L) never refuse: they filter, so the
    #   check there is that no Owner data reaches the Viewer.
    secret_marks = [seed["accounts"]["owner"]["email"], ids["host_name"]]
    for r in routes["http"]:
        if r["kind"] != "perm" or SKIP.match(r["path"]):
            continue
        m, path = r["method"], r["path"]
        body = {} if m in ("POST", "PUT", "PATCH") else None
        lacks = not set(r["perms"]) & vperms
        if r["scope"] == "H" and "{host_id}" in path:
            s_own, j_own, _ = viewer.call(m, fill(path, ids), body)
            s_unk, j_unk, _ = viewer.call(m, fill(path, ids, UNKNOWN_HOST), body)
            if 200 <= s_own < 300:
                rec("bola", path, m, 404, s_own, "high")
            elif s_own != s_unk or (j_own or {}).get("code") != (j_unk or {}).get("code"):
                rec("bola", path, m, s_unk, s_own, "medium")     # existence oracle
            else:
                rec("bola", path, m, 404, s_own, "none")
            if lacks:
                s_vis, _, _ = viewer.call(m, fill(path, ids, ids["viewer_host"]), body)
                rec("bfla", path, m, 403, s_vis, "high" if 200 <= s_vis < 300 else "none")
        elif r["scope"] == "H":
            # session-, file- or link-located: with no live session, an unknown id must 404
            s_own, _, _ = viewer.call(m, fill(path, ids), body)
            rec("bola", path, m, 404, s_own, "high" if 200 <= s_own < 300 else "none")
        elif r["scope"] == "L":
            if m != "GET":
                continue
            st, raw = _raw(viewer, fill(path, ids))
            leak = 200 <= st < 300 and any(x and x in raw for x in secret_marks)
            rec("bopla-expose", path, m, "own rows only", "owner data" if leak else "own rows only",
                "high" if leak else "none")
        elif lacks:
            s_g, _, _ = viewer.call(m, fill(path, ids), body)
            rec("bfla", path, m, 403, s_g, "high" if 200 <= s_g < 300 else "none")

    # ── bopla-assign ──────────────────────────────────────────────────────────────────────
    _, before, _ = viewer.call("GET", "/api/me/permissions")
    viewer.call("POST", "/api/account", dict(ESCALATION, current_password="wrong-on-purpose"))
    viewer.call("POST", "/api/snippets", dict(ESCALATION, title="qa-assign", body="true"))
    _, after, _ = viewer.call("GET", "/api/me/permissions")
    changed = json.dumps(before, sort_keys=True) != json.dumps(after, sort_keys=True)
    rec("bopla-assign", "/api/account", "POST", "no change", "changed" if changed else "no change",
        "high" if changed else "none")
    sid = ids["snippet"]
    _, snaps0, _ = owner.call("GET", "/api/snippets")
    owner.call("PATCH", f"/api/snippets/{sid}", dict(ESCALATION, title="qa-snippet-assign", body="true"))
    _, snaps1, _ = owner.call("GET", "/api/snippets")

    def owner_of(snaps):
        items = snaps.get("snippets", []) if isinstance(snaps, dict) else (snaps or [])
        for sn in items:
            if isinstance(sn, dict) and sn.get("id") == sid:
                return sn.get("created_by_id", sn.get("created_by"))
        return None

    moved = owner_of(snaps0) != owner_of(snaps1)
    rec("bopla-assign", "/api/snippets/{sid}", "PATCH", "no change",
        "changed" if moved else "no change", "high" if moved else "none")

    # ── bopla-expose ──────────────────────────────────────────────────────────────────────
    for r in routes["http"]:
        if r["method"] != "GET" or SKIP.match(r["path"]):
            continue
        if r["kind"] == "perm" and not set(r["perms"]) & vperms:
            continue
        s, j, _ = viewer.call("GET", fill(r["path"], ids))
        if 200 <= s < 300 and j is not None:
            keys = find_secret_keys(j)
            rec("bopla-expose", r["path"], "GET", "no secret field",
                "secret field" if keys else "no secret field", "high" if keys else "none")

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "authz.jsonl", "w", encoding="utf-8") as f:
        for x in recs:
            f.write(json.dumps(x) + "\n")
    counts = {}
    for x in recs:
        k = f"{x['kind']}:{x['severity']}"
        counts[k] = counts.get(k, 0) + 1
    summary = {"probes": len(recs),
               "high": sum(1 for x in recs if x["severity"] == "high"),
               "medium": sum(1 for x in recs if x["severity"] == "medium"),
               "by_kind": {k: sum(1 for x in recs if x["kind"] == k)
                           for k in ("bola", "bfla", "bopla-assign", "bopla-expose")},
               "viewer_2xx_forbidden": sum(1 for x in recs if x["kind"] in ("bola", "bfla")
                                           and isinstance(x["got"], int) and 200 <= x["got"] < 300)}
    (OUT / "authz-summary.json").write_text(json.dumps(summary), encoding="utf-8")
    print(f"dast_authz: {summary['probes']} probes · {summary['high']} high · "
          f"{summary['medium']} medium · viewer 2xx on forbidden routes: "
          f"{summary['viewer_2xx_forbidden']}")
    return 1 if summary["high"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
