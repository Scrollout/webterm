#!/usr/bin/env python3
"""Local SAST report (spec 003, T010, FR-016): .qa/sast/sast-report.html.

Reads .qa/sast/findings.json (written by sastgate.py on local runs only) and renders every
finding with file, line, code, rule, severity, explanation, fix and new/known. New findings
come first. With GITHUB_ACTIONS=true it writes nothing and exits 0: line numbers and code stay
local (spec 003 clarification Q1).

usage: sast_html.py [--dir .qa/sast]
Exit: 0 written or skipped · 2 findings.json unreadable.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import result  # noqa: E402

CSS = """body{font:15px/1.5 system-ui,sans-serif;color:#1f2328;max-width:80rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.5rem}h2{font-size:1.25rem;margin-top:2rem;border-bottom:1px solid #d0d7de}
table{border-collapse:collapse;width:100%;margin:.5rem 0 1rem}th,td{border:1px solid #d0d7de;padding:.3rem .5rem;text-align:left;vertical-align:top}
th{background:#f6f8fa}code{font-size:.85em;word-break:break-all}.high{color:#b42318;font-weight:700}.medium{color:#b54708;font-weight:600}
.low{color:#656d76}.new{color:#b42318;font-weight:700}.muted{color:#656d76}.pass{color:#1a7f37;font-weight:700}
.fail{color:#b42318;font-weight:700}.warn{color:#b54708;font-weight:700}"""
VERDICT = {"pass": "No new security finding.",
           "warn": "No new high or medium finding; some items need a look (new low, stale or overdue).",
           "fail": "New high or medium findings: fix them, or add a reviewed baseline entry."}


def _e(v) -> str:
    return html.escape(str(v if v is not None else ""))


def _table(cols, rows) -> str:
    head = "".join(f'<th scope="col">{_e(c)}</th>' for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render(doc: dict) -> str:
    m, st = doc.get("metrics", {}), doc.get("status", "pass")
    fs = doc.get("findings", [])
    new = [f for f in fs if not f.get("baselined")]
    known = [f for f in fs if f.get("baselined")]
    out = ["<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
           "<title>Source code security (SAST) report</title>",
           f"<style>{CSS}</style></head><body>",
           "<h1>Source code security (SAST) report</h1>",
           "<p class=\"muted\">Bandit and the project Semgrep rules on gateway/app, agent and "
           "frontend/src. Local report: it shows code, so it is never uploaded from CI.</p>",
           f"<p class=\"{_e(st)}\">Result: {_e(st.upper())}. {_e(VERDICT.get(st, ''))}</p>",
           _table(["New high", "New medium", "New low", "Known (baselined)", "Stale entries", "Overdue reviews"],
                  [[_e(m.get("new_high", 0)), _e(m.get("new_medium", 0)), _e(m.get("new_low", 0)),
                    _e(m.get("baselined", 0)), _e(m.get("stale", 0)), _e(m.get("overdue", 0))]])]
    cols = ["Severity", "Where", "Code", "Rule", "What is wrong", "How to fix"]

    def rows(items):
        return [[f'<span class="{_e(f["severity"])}">{_e(f["severity"])}</span>',
                 f'<code>{_e(f["file"])}:{_e(f["line"])}</code>',
                 f'<code>{_e(f.get("snippet", ""))}</code>',
                 f'{_e(f["rule"])}<br><span class="muted">{_e(f["tool"])} · {_e(f["class"])}</span>',
                 _e(f.get("explanation", "")), _e(f.get("fix", ""))] for f in items]

    out.append(f"<h2>New findings ({len(new)})</h2>")
    out.append(_table(cols, rows(new)) if new else "<p>None.</p>")
    if doc.get("stale"):
        out.append(f"<h2>Stale baseline entries ({len(doc['stale'])})</h2>"
                   "<p>The code these entries covered is gone. Remove them from "
                   "<code>tests/fixtures/quality/sast-baseline.json</code>.</p>")
        out.append(_table(["Rule", "File", "Review by"],
                          [[_e(e["rule"]), f"<code>{_e(e['file'])}</code>", _e(e["review_by"])] for e in doc["stale"]]))
    if doc.get("overdue"):
        out.append(f"<h2>Overdue reviews ({len(doc['overdue'])})</h2>"
                   "<p>Review each entry: fix the code, or confirm and move <code>review_by</code>.</p>")
        out.append(_table(["Rule", "File", "Review by"],
                          [[_e(e["rule"]), f"<code>{_e(e['file'])}</code>", _e(e["review_by"])] for e in doc["overdue"]]))
    out.append(f"<h2>Known findings ({len(known)})</h2>"
               "<p class=\"muted\">In the reviewed baseline. They do not fail the gate until reviewed.</p>")
    out.append(_table(cols, rows(known)) if known else "<p>None.</p>")
    out.append("</body></html>\n")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Local SAST HTML report.")
    ap.add_argument("--dir", default=str(Path(result.QA_DIR) / "sast"))
    a = ap.parse_args(argv)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return 0
    d = Path(a.dir)
    src = d / "findings.json"
    if not src.exists():
        return 0
    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"sast_html: cannot read {src}: {e}", file=sys.stderr)
        return 2
    (d / "sast-report.html").write_text(render(doc), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
