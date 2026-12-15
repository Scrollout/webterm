#!/usr/bin/env python3
"""Release gate (spec 001, T034, FR-027, research R11).

Runs on `v*` tags and on manual runs with `gate=true`, after `dast`. It fails when:
- the `dast` result is `fail` or missing (an active scan must have run);
- the `sql` result is `fail` (when the SQL check exists);
- the `sast` or `sca` result is `fail` (spec 003 FR-018; missing adds no reason);
- any open issue carries the label `qa:fuzz-triage` (an untriaged fuzz crash).

The issue count comes from the GitHub REST API with the job's read-only token
(`issues: read`). Only the count is used; titles and bodies are never read.
Locally, without GH_TOKEN and GITHUB_REPOSITORY, the issue check is skipped.

usage: gate.py [--dir .qa]
Exit: 0 pass · 1 fail · 2 the API could not be read.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import result  # noqa: E402

LABEL = "qa:fuzz-triage"


def status_of(d: Path, method: str):
    p = d / f"qa-result-{method}.json"
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
        result.validate(obj)
        return obj["status"]
    except (OSError, ValueError):
        return None


def open_triage_issues():
    """Number of open issues with the triage label, or None when not in CI."""
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    if not token or not repo:
        return None
    url = f"{api}/repos/{repo}/issues?state=open&labels={LABEL}&per_page=100"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}",
                                               "Accept": "application/vnd.github+json",
                                               "User-Agent": "qa-gate"})
    with urllib.request.urlopen(req, timeout=20) as r:
        items = json.loads(r.read())
    return sum(1 for i in items if "pull_request" not in i)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Release gate.")
    ap.add_argument("--dir", default=str(result.QA_DIR))
    a = ap.parse_args(argv)
    d = Path(a.dir)
    reasons = []
    dast = status_of(d, "dast")
    if dast in (None, "fail"):
        reasons.append("dast " + (dast or "missing"))
    for m in ("sql", "sast", "sca"):
        if status_of(d, m) == "fail":
            reasons.append(f"{m} fail")
    try:
        triage = open_triage_issues()
    except (urllib.error.URLError, ValueError, OSError):
        print("gate: could not read the issue list", file=sys.stderr)
        return 2
    if triage:
        reasons.append(f"{triage} open {LABEL}")
    status = "fail" if reasons else "pass"
    headline = ("blocked: " + ", ".join(reasons)) if reasons else "release ready"
    metrics = {"triage_open": triage if triage is not None else -1,
               "dast_ok": 1 if dast in ("pass", "warn") else 0}
    result.write_result("gate", status, headline[:60], metrics)
    print(f"gate: {status}" + (f" ({', '.join(reasons)})" if reasons else ""))
    return 1 if reasons else 0


if __name__ == "__main__":
    sys.exit(main())
