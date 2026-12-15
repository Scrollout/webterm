#!/usr/bin/env python3
"""Quality at a glance: one aggregate block for the CI run summary (spec 003 FR-021a).

usage: glance.py [--dir .qa] [--report .qa/report/report.json]

Reads the validated result files (through sum.py, so a malformed result is skipped) and the
findings table of report.json. Prints only numbers, fixed labels and check names, so it
cannot carry a secret, a line number or code. Appends to $GITHUB_STEP_SUMMARY when set,
else prints to stdout. Always exits 0: a summary never fails a run.
"""
import argparse
import collections
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import result  # noqa: E402
import sum as qsum  # noqa: E402

PRIOS = ("high", "medium", "low")


def _n(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _pct(v):
    return f"{v:.2f}%" if _n(v) is not None else "not measured"


def _prio(c):
    total = sum(c.values())
    parts = [f"{c[p]} {p}" for p in PRIOS if c[p]]
    return f"{total}" + (f": {' · '.join(parts)}" if parts else "")


def findings(report: Path):
    """Count open findings by source (ID prefix) and priority. Unreadable report → None."""
    try:
        doc = json.loads(report.read_text(encoding="utf-8"))
        t = doc["findings"]
        cols = t["columns"]
        i_p, i_id = cols.index("Priority"), cols.index("ID")
    except (OSError, ValueError, KeyError, TypeError):
        return None
    by = collections.defaultdict(collections.Counter)
    for r in t.get("rows") or []:
        if not isinstance(r, list) or len(r) <= max(i_p, i_id) or r[i_p] not in PRIOS:
            continue
        src = r[i_id][:1] if isinstance(r[i_id], str) and r[i_id][:1] in "FGDCS" else "?"
        by[src][r[i_p]] += 1
        by["all"][r[i_p]] += 1
    return by


def render(qa: Path, report: Path) -> str:
    rows, _invalid = qsum._load(qa)
    ordered = [rows[m] for m in result.METHODS if m in rows]
    st = collections.Counter(r["status"] for r in ordered)
    failed = [qsum.LABELS.get(r["method"], r["method"]) for r in ordered if r["status"] == "fail"]
    sha = (ordered[0]["commit"] if ordered else os.environ.get("GITHUB_SHA", ""))[:7] or "local"
    m = {k: (rows[k].get("metrics") or {}) for k in rows}

    def has(k):
        return k in rows

    out = [f"### Quality at a glance · {sha} · {'fail' if failed else 'pass'}", "",
           "| Area | Figures |", "|------|---------|"]
    checks = f"{len(ordered)} run: {st['pass']} pass · {st['warn']} warn · {st['fail']} fail"
    if failed:
        checks += f" ({', '.join(failed)})"
    out.append(f"| Checks | {checks} |")

    cov = []
    if has("cov-py"):
        cov.append(f"backend {_pct(m['cov-py'].get('line'))} line, {_pct(m['cov-py'].get('branch'))} branch")
    if has("cov-web"):
        cov.append(f"frontend {_pct(m['cov-web'].get('line'))} line, {_pct(m['cov-web'].get('branch'))} branch")
    if has("cov-py") and _n(m["cov-py"].get("agent_line")) is not None:
        cov.append(f"host agent {_pct(m['cov-py']['agent_line'])} line (not gated)")
    out.append(f"| Test coverage | {' · '.join(cov) if cov else 'not run'} |")

    strength = []
    if has("mut") and _n(m["mut"].get("lowest")) is not None:
        strength.append(f"mutation score lowest {_pct(m['mut']['lowest'])}")
    if has("prop") and _n(m["prop"].get("cases")) is not None:
        strength.append(f"{m['prop']['cases']} property cases")
    if has("formal") and _n(m["formal"].get("models")) is not None:
        strength.append(f"formal models {m['formal'].get('hold', 0)}/{m['formal']['models']} hold")
    if strength:
        out.append(f"| Test strength | {' · '.join(strength)} |")

    by = findings(report)
    if by is None:
        out.append("| Open problems | report not built |")
    else:
        out.append(f"| **Open problems** | **{_prio(by['all'])}** |")
        out.append(f"| · reviewed bugs (F) | {_prio(by['F'])} |")
        if by["S"]:
            out.append(f"| · package advisories (S) | {_prio(by['S'])} |")
        if has("sast"):
            s = m["sast"]
            new = sum(_n(s.get(k)) or 0 for k in ("new_high", "new_medium", "new_low"))
            out.append(f"| · source code, SAST (C) | {_prio(by['C'])} (rule and file groups) · "
                       f"{(_n(s.get('baselined')) or 0) + new} places · {new} new |")
        if has("sca"):
            s = m["sca"]
            shipped = sum(_n(s.get(k)) or 0 for k in ("critical", "high", "medium", "low", "unknown"))
            hi = (_n(s.get("critical")) or 0) + (_n(s.get("high")) or 0)
            image = ("image built from this commit" if s.get("image_scanned") else
                     "published upstream image (warn only)" if s.get("image_upstream") else "image not scanned")
            img = _n(s.get("image_open")) or 0
            out.append(f"| · shipped packages, SCA | lock files {shipped - img} open · {image} {img} open · "
                       f"{hi} critical or high in all |")
            out.append(f"| · build tools, SCA (warn only) | {_n(s.get('build_tools')) or 0} advisories · "
                       f"{_n(s.get('build_tools_high')) or 0} critical or high |")
        if has("dast"):
            s = m["dast"]
            out.append(f"| · live app, DAST | {_n(s.get('high')) or 0} high · {_n(s.get('medium')) or 0} medium · "
                       f"{_n(s.get('authz_high')) or 0} access-control high · "
                       f"{_n(s.get('contract_5xx')) or 0} server errors |")
        out.append(f"| · test gaps (G) · design debt (D) | {sum(by['G'].values())} · {sum(by['D'].values())} |")
    out += ["", "Details: artifact `qa-report` (findings.html, report.html)."]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".qa")
    ap.add_argument("--report", default=None)
    a = ap.parse_args(argv)
    qa = Path(a.dir)
    text = render(qa, Path(a.report) if a.report else qa / "report" / "report.json")
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
