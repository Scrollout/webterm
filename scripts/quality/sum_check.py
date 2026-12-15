#!/usr/bin/env python3
"""Leak check for the QA summary (spec 001, contracts/summary.md, FR-043).

1. Plant secret-like strings in every field the schema or result.py rejects,
   plus a headline that is too long, and check that result.build refuses each.
2. Write the same poisoned results straight to disk (as a hostile job could),
   render the summary, and check that no planted string reaches the output.

Exit 0 when nothing leaks, 1 on any leak or acceptance.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import result  # noqa: E402
import sum as summary  # noqa: E402
import glance  # noqa: E402

SHA = "a" * 40
RUN = "urn:qa:local"
# Shapes a leak would take: token, URL with input, path, cookie, private key, email.
PLANTS = [
    "ghp_PLANTEDqa7Zr0kX9vT2LmQ4wN8sY1bC3dF5hJ",
    "https://ci.invalid/api/hosts?token=PLANTEDurl",
    "/srv/webterm/PLANTED/secret.key",
    "wt_session=PLANTEDcookie0123456789abcdef",
    "-----BEGIN PRIVATE KEY-----PLANTEDkey",
    "PLANTED.person@example.invalid",
]


def _base(**over):
    obj = {"v": 1, "method": "dast", "status": "pass", "headline": "0 high · 0 med",
           "metrics": {"high": 0}, "commit": SHA, "run": RUN}
    obj.update(over)
    return obj


def poisoned(plant: str):
    """Results that each carry the plant in one field that must be refused."""
    return [
        _base(detail=plant),                               # unknown field
        _base(evidence={"url": plant}),                    # unknown nested field
        _base(metrics={"high": plant}),                    # non-number metric
        _base(metrics={plant: 1}),                         # metric name
        _base(headline=plant),                             # secret-shaped headline
        _base(headline="0 high · " + "x" * 60 + plant),    # too long
        _base(artifact=plant),                             # artifact name
        _base(method=plant),                               # method
        _base(status=plant),                               # status
        _base(commit=plant),                               # commit
        _base(run=plant + " " + plant),                    # run
        _base(baseline=plant),                             # baseline
        _base(seconds=plant),                              # seconds
        _base(sealed=plant),                               # sealed
    ]


def main() -> int:
    leaks = 0
    # 1. result.py must refuse every poisoned result.
    for plant in PLANTS:
        for i, obj in enumerate(poisoned(plant)):
            try:
                result.validate(obj)
            except result.ResultError:
                continue
            leaks += 1
            print(f"sum_check: LEAK: case {i} accepted by result.validate", file=sys.stderr)
    try:
        result.build("dast", "pass", "0 high " + PLANTS[0])
        leaks += 1
        print("sum_check: LEAK: result.build accepted a planted headline", file=sys.stderr)
    except result.ResultError:
        pass

    # 2. sum.py must not print any plant, even from files written around result.py.
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        n = 0
        for plant in PLANTS:
            for obj in poisoned(plant):
                n += 1
                (d / f"qa-result-x{n}.json").write_text(json.dumps(obj), encoding="utf-8")
        (d / "qa-result-raw.json").write_text("not json " + PLANTS[0], encoding="utf-8")
        # one valid row, so the table itself is rendered
        (d / "qa-result-cov-py.json").write_text(json.dumps(
            {"v": 1, "method": "cov-py", "status": "pass", "headline": "84.21% line · 71.03% branch",
             "metrics": {"line": 84.21, "agent_line": 58.1}, "baseline": 84.33,
             "artifact": "cov-py", "commit": SHA, "run": RUN}), encoding="utf-8")
        out = summary.render(d)
        # 3. glance.py (spec 003 FR-021a) on the same results and a report with planted cells
        rows = [["high", "product bug", plant, plant, plant, f"F-{i:02d}", plant, plant, plant]
                for i, plant in enumerate(PLANTS, 1)] + [[plant, "x", "", "", "", plant, "", "", ""]
                                                         for plant in PLANTS]
        (d / "report.json").write_text(json.dumps({"findings": {"columns": [
            "Priority", "Kind", "Problem", "Fix", "Found by", "ID", "Title", "Where", "Impact"], "rows": rows}}),
            encoding="utf-8")
        glanced = glance.render(d, d / "report.json")
    for plant in PLANTS:
        for piece in {plant, plant.split("PLANTED")[1][:12] if "PLANTED" in plant else plant}:
            if "PLANTED" in out + glanced or piece in out + glanced:
                leaks += 1
                print("sum_check: LEAK: a planted string reached the summary", file=sys.stderr)
                break
    if "Quality at a glance" not in glanced or "| Open problems |" not in glanced.replace("**", ""):
        leaks += 1
        print("sum_check: the glance block did not render", file=sys.stderr)
    if "cov-py" not in out or "❌" not in out:
        leaks += 1
        print("sum_check: summary did not render the valid row and the refusal row", file=sys.stderr)
    lines = out.rstrip("\n").splitlines()
    if not lines or not lines[-1].startswith("Full report: artifact `qa-report`"):
        leaks += 1
        print("sum_check: the report link line is missing", file=sys.stderr)
    elif len(lines) - 1 > summary.MAX_LINES:
        leaks += 1
        print("sum_check: summary is longer than 15 lines", file=sys.stderr)

    print(f"sum_check: {len(PLANTS)} plants × {len(poisoned(''))} fields, leaks={leaks}")
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main())
