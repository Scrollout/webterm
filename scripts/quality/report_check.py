#!/usr/bin/env python3
"""Leak check for the QA report (spec 002, FR-016).

Copies the synthetic self-test inputs, plants secret-like values in them, builds
the report and checks that no planted value reaches report.md, report.html,
report.json or comment.md. Plants: the summary leak check set (token, URL with
a query, path, cookie, private key, address) plus a diff hunk, a Python stack
trace and a TLC trace. Each plant goes, in turn:

  1. into every string of every result file;
  2. into every string of every detail file;
  3. into every value (numbers too) of every detail file;
  4. into an unknown field added to every object of every detail file.

Each build runs twice: as CI does (any refused value fails it, nothing written)
and with refused values kept as "[withheld]", so the check sees real output.
Prints counts only. Exit 0 when nothing leaks, 1 on a leak.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report  # noqa: E402
import sum_check  # noqa: E402

MARK = "PLANTED"
PLANTS = sum_check.PLANTS + [
    "@@ -1,2 +1,2 @@ PLANTEDdiff",
    'Traceback (most recent call last): File "PLANTED.py", line 1',
    "State 2: <Next> /\\ PLANTEDtlc = 1",
    "PLANTEDtoken0aB1cD2eF3gH4iJ5kL6mN7oP8",
]
OUTPUTS = ("report.json", "report.md", "report.html", "comment.md")


def _walk(obj, plant, every):
    """Return obj with each string (or each leaf, if every) replaced by plant."""
    if isinstance(obj, dict):
        return {k: _walk(v, plant, every) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk(v, plant, every) for v in obj]
    if isinstance(obj, str) or every:
        return plant
    return obj


def _extra(obj, plant):
    if isinstance(obj, dict):
        return dict({k: _extra(v, plant) for k, v in obj.items()}, evidence=plant)
    if isinstance(obj, list):
        return [_extra(v, plant) for v in obj]
    return obj


MODES = {
    "result strings": (True, lambda o, p: _walk(o, p, False)),
    "detail strings": (False, lambda o, p: _walk(o, p, False)),
    "detail values": (False, lambda o, p: _walk(o, p, True)),
    "unknown fields": (False, _extra),
}


def _plant(qa: Path, plant: str, results: bool, fn) -> None:
    for p in qa.rglob("*.json"):
        if p.name.startswith("qa-result-") != results:
            continue
        p.write_text(json.dumps(fn(json.loads(p.read_text(encoding="utf-8")), plant)), encoding="utf-8")


def main() -> int:
    leaks = builds = refused = 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, plant in enumerate(PLANTS):
            for mode, (results, fn) in MODES.items():
                qa = Path(tmp) / f"qa{i}-{mode.replace(' ', '-')}"
                shutil.copytree(report.SELFTEST / "qa", qa)
                _plant(qa, plant, results, fn)
                for keep in (False, True):
                    out = qa / ("kept" if keep else "report")
                    rc, data = report.run(qa, "qa", out, keep_withheld=keep, quiet=True)
                    builds += 1
                    if not keep and data["withheld"]:
                        refused += 1
                        if rc != 1 or out.exists():
                            leaks += 1  # a refused value must fail the build and write nothing
                    for name in OUTPUTS:
                        f = out / name
                        if f.exists() and MARK in f.read_text(encoding="utf-8"):
                            leaks += 1
    # 5. fixture text (reasons, targets, keys, dates) reaches the debt section: plant it there
    today = report.dt.date(2026, 12, 15)
    for plant in PLANTS:
        entry = {k: plant for k in ("method", "target", "reason", "file", "rule", "line_sha", "suite",
                                    "property", "key", "operation", "check", "account", "review_by")}
        debt = report.build_debt({}, today, ref="HEAD", read=lambda n: json.dumps([entry]))
        data = report.check({"v": 1, "workflow": "qa", "run": {"id": 0, "url": None, "trigger": "local",
                             "ref": "x", "commit": "a" * 40, "started": "2026-12-15T00:00:00Z"},
                             "status": "pass", "overview": [], "sections": [], "debt": debt,
                             "compare": {"main_run": None, "main_date": None, "reason": None}, "withheld": 0})
        builds += 1
        text = json.dumps(data) + report.render_md(data) + report.render_html(data) + report.render_comment(data)
        if MARK in text:
            leaks += 1
    print(f"report_check: {len(PLANTS)} plants × {len(MODES) + 1} modes · {builds} builds · "
          f"{refused} refused as CI would · leaks={leaks}")
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main())
