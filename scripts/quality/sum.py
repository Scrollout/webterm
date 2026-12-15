#!/usr/bin/env python3
"""Render the QA summary table (spec 001, contracts/summary.md).

Reads `.qa/qa-result-*.json`, checks each file again with result.validate, and
prints at most 15 lines. Only schema fields are rendered: the headline verbatim,
numbers, the artifact name or `sealed`. An invalid file becomes a `fail` row with
a fixed text, never its content.

Output goes to $GITHUB_STEP_SUMMARY when set, else to stdout. Always exits 0:
the jobs themselves are the gates.

usage: sum.py [--dir DIR] [--title qa|qa-weekly]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import result  # noqa: E402

ICONS = {"pass": "✅", "fail": "❌", "warn": "⚠️", "skip": "⏭️"}
MAX_LINES = 15
MINUS = "−"


def _load(d: Path):
    """Return (rows by method, invalid count)."""
    rows, invalid = {}, 0
    for p in sorted(d.glob("qa-result-*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            result.validate(obj)
        except (OSError, ValueError):
            invalid += 1
            continue
        if obj["method"] in rows:
            invalid += 1  # two files claim one method: trust neither silently
            obj = dict(obj, status="fail", headline="duplicate result")
        rows[obj["method"]] = obj
    return rows, invalid


def _delta(obj) -> str:
    if obj.get("baseline") is None:
        return "—"
    m = obj.get("metrics") or {}
    if "delta" in m:
        d = m["delta"]
    elif "line" in m:
        d = m["line"] - obj["baseline"]
    else:
        d = 0.0
    d = round(d, 2)
    return f"{MINUS if d < 0 else '+'}{abs(d):.2f}"


def _detail(obj) -> str:
    if obj.get("sealed"):
        return "sealed"
    a = obj.get("artifact")
    return f"`{a}`" if a else "—"


# Plain names for readers who don't know the method ids (maintainer request 2026-12-15).
LABELS = {"cov-py": "Backend test coverage", "cov-web": "Frontend test coverage",
          "prop": "Property-based tests", "fuzz": "Fuzz testing", "mut": "Mutation testing",
          "sast": "Source code security (SAST)", "sca": "Dependency vulnerabilities, product (SCA)",
          "formal": "Formal model checks", "formal-deep": "Formal model checks (deep)",
          "dast": "Live app security scan", "sql": "SQL query safety",
          "sql-owners": "Database table ownership", "config": "Config usage",
          "deps": "Dependency vulnerabilities", "gate": "Release gate"}
TITLES = {"qa": "Quality checks", "qa-weekly": "Quality checks (weekly)"}


def _report_line(title):
    """The one line past the 15-line table (spec 002 FR-009): where the full report is."""
    pr = title == "qa" and os.environ.get("QA_REPORT_COMMENT") == "true"
    return ["", "Full report: artifact `qa-report`" + (" and the PR comment." if pr else ".")]


def render(d: Path, title: str = "qa") -> str:
    rows, invalid = _load(d)
    ordered = [rows[m] for m in result.METHODS if m in rows]
    failed = invalid > 0 or any(r["status"] == "fail" for r in ordered)
    sha = (ordered[0]["commit"] if ordered else os.environ.get("GITHUB_SHA", ""))[:7] or "local"
    out = [f"### {TITLES.get(title, title)} · {sha} · {'fail' if failed else 'pass'}", ""]
    if not ordered and not invalid:
        out.append("_No results._")
        return "\n".join(out) + "\n"
    out += ["| Check | Status | Result | vs baseline | Report |",
            "|-------|--------|--------|-------------|--------|"]
    footer = []
    cov = rows.get("cov-py", {}).get("metrics") or {}
    if "agent_line" in cov:
        scope = "CI + local" if cov.get("local_included") else "CI only"
        footer = ["", f"Host agent test coverage (not gated, {scope}): {cov['agent_line']:.2f}% line"]
    link = _report_line(title)  # its blank separator counts in the 15 lines; the link line does not
    budget = MAX_LINES - len(out) - len(footer) - (1 if invalid else 0) - (1 if link else 0)
    shown = ordered if len(ordered) <= budget else ordered[:budget - 1]
    for r in shown:
        out.append(f"| {LABELS.get(r['method'], r['method'])} | {ICONS[r['status']]} | {r['headline']} | "
                   f"{_delta(r)} | {_detail(r)} |")
    if len(shown) < len(ordered):
        out.append(f"| … | | {len(ordered) - len(shown)} more in the job logs | | |")
    if invalid:
        out.append(f"| Invalid result files | {ICONS['fail']} | {invalid} result file(s) refused | — | — |")
    return "\n".join(out + footer + link) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Render the QA summary table.")
    ap.add_argument("--dir", default=str(result.QA_DIR))
    ap.add_argument("--title", default="qa", choices=("qa", "qa-weekly"))
    a = ap.parse_args(argv)
    text = render(Path(a.dir), a.title)
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        try:
            with open(target, "a", encoding="utf-8") as f:
                f.write(text)
            return 0
        except OSError:
            pass
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # the summary never fails the job (contract)
        print("sum: could not render the summary", file=sys.stderr)
        sys.exit(0)
