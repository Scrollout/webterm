#!/usr/bin/env python3
"""Property-test gate (spec 001, T044, FR-015 to FR-018).

Reads the private suite reports .qa/prop/<suite>.json written by tests/prop/_profiles.py,
compares findings with tests/fixtures/quality/prop-findings.json (read from the base
branch, FR-034), and writes result `prop` plus the structured report .qa/prop/report.json.

These suites test the product and never change it: a failing property is a finding.
- a finding listed in the baseline (not expired) → known: the check is `warn`;
- a finding not listed → new: the check is `fail`;
- a baseline entry whose property now passes → stale: listed, so the entry can go.
The console shows counts only; inputs stay in .qa/prop/ (FR-043).

usage: propgate.py --suites N [--expected N] [--profile ci|fuzz]
Exit: 0 pass/warn · 1 fail · 2 input missing.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import basefile  # noqa: E402
import result  # noqa: E402

ROOT = HERE.parent.parent
PROP_DIR = result.QA_DIR / "prop"
BASELINE = "tests/fixtures/quality/prop-findings.json"
DEFERRED = "tests/fixtures/quality/deferred-targets.json"


def check_baseline(entries, deferred, today=None):
    """(active keys, expired count, errors). Same rules as the contract baseline."""
    today = today or dt.date.today()
    targets = {t.get("target") for t in deferred or [] if isinstance(t, dict) and t.get("method") == "prop"}
    keys, expired, errors = set(), 0, []
    if not isinstance(entries, list):
        return set(), 0, ["the findings baseline is not a JSON array"]
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            errors.append(f"entry {i}: not an object")
        elif not re.match(r"^[a-z0-9_]+_prop$", str(e.get("suite", ""))) or \
                not re.match(r"^prop_[a-z0-9_]+$", str(e.get("property", ""))):
            errors.append(f"entry {i}: bad suite or property")
        elif len(str(e.get("reason", "")).strip()) < 20:
            errors.append(f"entry {i}: reason shorter than 20 characters")
        elif e.get("deferred") not in targets:
            errors.append(f"entry {i}: deferred target not in {DEFERRED} (method prop)")
        else:
            try:
                review_by = dt.date.fromisoformat(str(e.get("review_by")))
            except ValueError:
                errors.append(f"entry {i}: bad review_by date")
                continue
            if review_by < today:
                expired += 1
            else:
                keys.add((e["suite"], e["property"]))
    return keys, expired, errors


def evaluate(reports, baseline_keys):
    props = [p for r in reports for p in r.get("properties", [])]
    findings = [(p["suite"], p["property"]) for p in props if p.get("status") == "finding"]
    known = [f for f in findings if f in baseline_keys]
    new = [f for f in findings if f not in baseline_keys]
    stale = sorted(baseline_keys - set(findings))
    return props, known, new, stale


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Property-test gate.")
    ap.add_argument("--suites", type=int, required=True, help="suite files found by prop.sh")
    ap.add_argument("--failed-suites", type=int, default=0, help="suites that did not run")
    ap.add_argument("--profile", default="ci", choices=("ci", "fuzz"))
    ap.add_argument("--dir", default=str(PROP_DIR))
    a = ap.parse_args(argv)
    d = Path(a.dir)
    reports = []
    for f in sorted(d.glob("*_prop.json")):
        try:
            reports.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            a.failed_suites += 1
    try:
        base = json.loads(basefile.read(BASELINE, allow_missing=True))
        deferred = json.loads(basefile.read(DEFERRED, allow_missing=True))
    except basefile.BaseFileError as e:
        print(f"prop: {e}", file=sys.stderr)
        return 2
    keys, expired, errors = check_baseline(base, deferred)
    props, known, new, stale = evaluate(reports, keys)
    cases = sum(int(p.get("cases", 0)) for p in props)
    status = "pass"
    if errors or new or a.failed_suites or len(reports) < a.suites:
        status = "fail"
    elif known or stale:
        status = "warn"
    metrics = {"targets": len(reports), "properties": len(props), "cases": cases,
               "findings": len(known) + len(new), "known": len(known), "new": len(new),
               "stale": len(stale), "expired": expired, "suites_failed": a.failed_suites}
    # structured report (private detail stays in the per-suite files)
    report = {"profile": a.profile, "metrics": metrics,
              "findings": [{"suite": s, "property": p, "baselined": (s, p) in keys} for s, p in known + new],
              "stale_baseline": [{"suite": s, "property": p} for s, p in stale],
              "baseline_errors": errors}
    d.mkdir(parents=True, exist_ok=True)
    (d / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    headline = f"{len(reports)} targets · {cases} cases · {len(known)} known · {len(new)} new findings"
    if a.failed_suites or len(reports) < a.suites:
        headline = f"{max(a.suites - len(reports), a.failed_suites)} suite(s) did not run"
    if errors:
        headline = "findings baseline rejected"
    if a.profile == "ci":
        result.write_result("prop", status, headline[:60], metrics, artifact="prop-report")
    print("prop: " + " · ".join(f"{k}={v}" for k, v in sorted(metrics.items())))
    for e in errors:
        print(f"prop: baseline rejected: {e}")
    if stale:
        print(f"prop: {len(stale)} baseline entr(y/ies) no longer fail: remove them")
    print(f"prop: {status}")
    return 1 if status == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
