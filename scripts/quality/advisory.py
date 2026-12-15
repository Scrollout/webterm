#!/usr/bin/env python3
"""Private crash reporting for the weekly fuzz campaign (spec 001, T046, FR-044, FR-045).

report (default): for each new crash in .qa/fuzz/crashes.json
  1. create a PRIVATE repository security advisory draft with the full detail
     (topic, property, exception, input_repr, seed, commit, run_url) — QA_ADVISORY_TOKEN,
     a fine-grained token with "Repository security advisories: write";
  2. open a PUBLIC issue, label `qa:fuzz-triage`, title
     `fuzz: crash found, triage pending (#<opaque id>)`, with a generic body. The opaque id
     is a random 8-hex token, written only into the private advisory (FR-045) — GH_TOKEN
     (the job's GITHUB_TOKEN with issues: write).
  Neither the handler nor the input is public. Nothing is printed but counts.

--audit-closed [--days N]: list `qa:fuzz-triage` issues closed in the last N days (default 8).
  Reopen each whose closing comment has no `Reason:` line or no `GHSA-` advisory id, with a
  generic comment that names the missing part (FR-044). Needs GH_TOKEN with issues: write only.

--dry-run: print the requests (method, path, field names) instead of sending them.
Exit: 0 done · 1 an API call failed · 2 a token or input is missing.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CRASHES = ROOT / ".qa" / "fuzz" / "crashes.json"
LABEL = "qa:fuzz-triage"
API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
ISSUE_BODY = (
    "The weekly fuzz campaign found a crash. The detail is in a private security advisory "
    "that only maintainers can open.\n\n"
    "**To close this issue**, add a comment with:\n"
    "- a line `Reason: <why it is closed>` (fixed, not a defect, duplicate…);\n"
    "- the advisory id (`GHSA-xxxx-xxxx-xxxx`).\n\n"
    "An issue closed without both is reopened by the weekly audit. "
    "Open `qa:fuzz-triage` issues block release tags (qa / gate)."
)


class ApiFail(Exception):
    pass


def call(method, path, token, body=None, dry=False):
    if dry:
        fields = sorted(body) if isinstance(body, dict) else []
        print(f"advisory: dry-run {method} {path} fields={fields}")
        return {"ghsa_id": "GHSA-dry0-dry0-dry0", "html_url": "", "number": 0} if method == "POST" else []
    req = urllib.request.Request(API + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}",
                                          "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28",
                                          "User-Agent": "qa-advisory"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise ApiFail(f"{method} {path.split('?')[0]} → {e.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ApiFail(f"{method} {path.split('?')[0]} → {type(e).__name__}") from None


def advisory_body(c: dict, opaque: str) -> dict:
    """The private advisory draft. Every field of data-model.md Fuzz crash is here."""
    desc = "\n".join([
        f"Public issue id: `#{opaque}` (title `fuzz: crash found, triage pending (#{opaque})`).",
        "",
        f"- topic: `{c.get('topic')}`",
        f"- property: `{c.get('property')}`",
        f"- exception: `{c.get('exception')}`",
        f"- seed: `{c.get('seed')}`",
        f"- commit: `{c.get('commit')}`",
        f"- run: {c.get('run_url')}",
        "",
        "Reproducing input (Hypothesis output, shrunk):",
        "```",
        str(c.get("input_repr", ""))[:20000],
        "```",
        "",
        "Reproduce: `QA_PROFILE=ci python tests/prop/%s.py` after adding the input as an `@example`."
        % c.get("topic"),
    ])
    return {"summary": f"fuzz crash #{opaque} ({c.get('exception')})"[:1024],
            "description": desc,
            "vulnerabilities": [{"package": {"ecosystem": "other", "name": "evershell"}}]}


def report(repo, dry) -> int:
    try:
        crashes = json.loads(CRASHES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("advisory: no crashes.json", file=sys.stderr)
        return 2
    if not crashes:
        print("advisory: 0 crashes")
        return 0
    adv_token = os.environ.get("QA_ADVISORY_TOKEN", "")
    gh_token = os.environ.get("GH_TOKEN", "") or os.environ.get("GITHUB_TOKEN", "")
    if not dry and (not adv_token or not gh_token):
        print("advisory: QA_ADVISORY_TOKEN and GH_TOKEN are required; nothing was published (FR-039)",
              file=sys.stderr)
        return 2
    done = 0
    for c in crashes:
        opaque = secrets.token_hex(4)
        try:
            call("POST", f"/repos/{repo}/security-advisories", adv_token, advisory_body(c, opaque), dry)
            call("POST", f"/repos/{repo}/issues", gh_token,
                 {"title": f"fuzz: crash found, triage pending (#{opaque})", "body": ISSUE_BODY,
                  "labels": [LABEL]}, dry)
        except ApiFail as e:
            print(f"advisory: {e}", file=sys.stderr)
            return 1
        done += 1
    print(f"advisory: {done} crash(es) reported privately, {done} public triage issue(s)")
    return 0


def missing_parts(comment_text: str) -> list:
    out = []
    if not re.search(r"(?im)^\s*reason\s*:\s*\S", comment_text or ""):
        out.append("a `Reason:` line")
    if not re.search(r"GHSA(-[23456789cfghjmpqrvwx]{4}){3}", comment_text or ""):
        out.append("the advisory id (`GHSA-…`)")
    return out


def audit_closed(repo, days, dry) -> int:
    token = os.environ.get("GH_TOKEN", "") or os.environ.get("GITHUB_TOKEN", "")
    if not dry and not token:
        print("advisory: GH_TOKEN is required for --audit-closed", file=sys.stderr)
        return 2
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    reopened = checked = 0
    try:
        issues = call("GET", f"/repos/{repo}/issues?state=closed&labels={LABEL}&since={since}&per_page=100",
                      token, dry=dry)
        for i in issues or []:
            if "pull_request" in i or not i.get("closed_at") or i["closed_at"] < since:
                continue
            checked += 1
            comments = call("GET", f"/repos/{repo}/issues/{i['number']}/comments?per_page=100", token, dry=dry)
            text = "\n".join(c.get("body") or "" for c in comments or [])
            missing = missing_parts(text)
            if missing:
                call("POST", f"/repos/{repo}/issues/{i['number']}/comments", token,
                     {"body": "Reopened by the weekly triage audit: the closing comment needs "
                              + " and ".join(missing) + "."}, dry)
                call("PATCH", f"/repos/{repo}/issues/{i['number']}", token, {"state": "open"}, dry)
                reopened += 1
    except ApiFail as e:
        print(f"advisory: {e}", file=sys.stderr)
        return 1
    print(f"advisory: audit {checked} closed · {reopened} reopened")
    return 0


def self_test() -> int:
    ok = missing_parts("Reason: fixed in 1.2\nGHSA-2c3x-pq7m-vw8h") == []
    ok &= missing_parts("fixed") == ["a `Reason:` line", "the advisory id (`GHSA-…`)"]
    ok &= missing_parts("Reason: dup") == ["the advisory id (`GHSA-…`)"]
    b = advisory_body({"topic": "t_prop", "property": "prop_x", "exception": "ValueError",
                       "input_repr": "x=1", "seed": 7, "commit": "abc", "run_url": "u"}, "deadbeef")
    ok &= all(k in b["description"] for k in ("t_prop", "prop_x", "ValueError", "x=1", "deadbeef", "abc"))
    title = "fuzz: crash found, triage pending (#deadbeef)"
    ok &= "t_prop" not in title and "prop_x" not in title and "t_prop" not in ISSUE_BODY
    print(f"advisory: self-test {'ok' if ok else 'FAILED'}")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Private fuzz crash reporting.")
    ap.add_argument("--audit-closed", action="store_true")
    ap.add_argument("--days", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo):
        print("advisory: GITHUB_REPOSITORY is not set", file=sys.stderr)
        return 2
    return audit_closed(repo, a.days, a.dry_run) if a.audit_closed else report(repo, a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
