#!/usr/bin/env python3
"""Build the public-safe QA report (spec 002, contracts/report-layout.md).

Reads `.qa/qa-result-*.json` (checked again with result.validate) and the plain
detail files of data-model.md "Detail files". Builds one report data object,
checks it against contracts/report-data.schema.json plus the secret patterns
below, and writes four files to --out:

    report.json  the checked data (a later run compares with it, FR-007)
    report.md    GitHub Markdown
    report.html  one self-contained HTML file (no script, link, image or font)
    comment.md   the PR comment body (contracts/pr-comment.md)

Any value that fails a check becomes "[withheld]" and is counted. A count above
zero fails the build before a file is written (FR-015). Logs print counts only.

Exit: 0 built · 1 withheld values, self-test or cross-check difference · 2 bad input or setup.

usage: report.py [--dir .qa] [--workflow qa|qa-weekly] [--out .qa/report]
       report.py --self-test
       report.py --cross-check DIR [--out DIR/report]
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import basefile  # noqa: E402
import result  # noqa: E402
import sum as summary  # noqa: E402

ROOT = result.ROOT
SCHEMA = ROOT / "specs" / "002-qa-report" / "contracts" / "report-data.schema.json"
SELFTEST = ROOT / "tests" / "fixtures" / "quality" / "report-selftest"
PROP_FINDINGS = "tests/fixtures/quality/prop-findings.json"
VERSION = "report.py 1"
WITHHELD = "[withheld]"
COMMENT_MAX = 65000   # bytes; GitHub allows 65 536 characters
MD_FOLD = 10          # Markdown lists longer than this sit in <details>
MINUS = "−"

# The figure behind "vs main" per method (data-model Report data.overview value).
PRIMARY = {"cov-py": "line", "cov-web": "line", "prop": "new", "fuzz": "new_crashes",
           "mut": "lowest", "formal": "hold", "formal-deep": "hold", "dast": "high",
           "sql": "sites", "sql-owners": "foreign_writes", "config": "env_reads", "deps": "high"}

# Shapes that never belong in the report, whatever field they reach (FR-015, FR-016).
SECRET = [re.compile(p) for p in (
    r"[A-Za-z][A-Za-z0-9+.-]*://",                       # URL (run links are checked apart)
    r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat|glpat|xox[abprs]|sk|pk)[-_][A-Za-z0-9]",
    r"AKIA[0-9A-Z]{8}",
    r"-----|PRIVATE KEY",
    r"\w=\S",                                            # assignment, cookie, query value
    r"[^\s@/]+@[^\s@/]+\.[A-Za-z]{2,}",                  # address
    r"@@ -\d|^[+-]{3} |^diff --git",                     # diff hunk
    r"Traceback|File \"|Error:|Exception:",              # stack trace
    r"State \d+:|/\\|\\/",                               # TLC trace (/\ and \/)
    r"^[/~]|\.\./|\\",                                    # absolute or parent path, backslash
    r"[\x00-\x1f\x7f]",
)]
_TOKEN = re.compile(r"[A-Za-z0-9_+=-]{28,}")       # long mixed-case run with digits: a key
_RUNURL = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/runs/[0-9]+$")


def log(msg: str) -> None:
    print(f"report: {msg}", file=sys.stderr)


# ---------------------------------------------------------------- small helpers

def _num(v):
    """A finite number, or None. Strings never become cells by accident."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return v


def _str(v):
    return v if isinstance(v, str) else None


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class Unavailable(Exception):
    """A section's detail file is missing or malformed."""


def table(title, columns, rows, limit=None, artifact=None):
    shown = rows if limit is None else rows[:limit]
    return {"title": title, "columns": list(columns), "rows": shown, "total": len(rows),
            "shown": len(shown), "artifact": artifact, "vs_main": None}


def _detail(qa: Path, rel: str, kind=(dict, list)):
    p = qa / rel
    if not p.is_file():
        raise Unavailable(f"detail file {rel} not found")
    obj = _load_json(p)
    if not isinstance(obj, kind):
        raise Unavailable(f"detail file {rel} is malformed")
    return obj


def _items(obj, key=None):
    seq = obj.get(key) if key and isinstance(obj, dict) else obj
    return [x for x in seq if isinstance(x, dict)] if isinstance(seq, list) else []


# ---------------------------------------------------------------- section builders
# Each takes (result, qa_dir) and returns tables. Unavailable -> "Detail not available".

def _figures(res):
    m = res.get("metrics") or {}
    return table("Figures", ("Figure", "Value"), [[k, v] for k, v in sorted(m.items())])


def _cov_tables(d, artifact, security):
    areas = [[_str(a.get("area")), _num(a.get("line")), _num(a.get("branch")), _num(a.get("base_line")),
              _num(a.get("base_branch")), "gated" if a.get("gated") is True else "not gated"]
             for a in _items(d, "areas")]
    out = [table("Coverage by area", ("Area", "Line %", "Branch %", "Baseline line %",
                                      "Baseline branch %", "Gate"), areas)]
    drops = sorted(([_str(x.get("file")), _num(x.get("line")), _num(x.get("base_line")), _num(x.get("delta")),
                     "yes" if x.get("in_ci", True) is True else "no"] for x in _items(d, "drops")),
                   key=lambda r: (r[3] if r[3] is not None else 0, r[0] or ""))
    out.append(table("Largest drops against the baseline", ("File", "Line %", "Baseline line %", "Change",
                                                            "Measured in CI"), drops, 20, artifact))
    if security:
        least = sorted(([_str(x.get("file")), _num(x.get("line")), "yes" if x.get("in_ci", True) is True else "no"]
                        for x in _items(d, "least_covered_security")),
                       key=lambda r: (r[1] if r[1] is not None else 0, r[0] or ""))
        out.append(table("Least-covered security-relevant modules", ("File", "Line %", "Measured in CI"),
                         least, 10, artifact))
    return out


def sec_cov_py(res, qa):
    return _cov_tables(_detail(qa, "cov/report-py.json", dict), "coverage-backend", True)


def sec_cov_web(res, qa):
    return _cov_tables(_detail(qa, "cov/web/report-web.json", dict), "coverage-frontend", False)


def sec_prop(res, qa):
    d = _detail(qa, "prop/report.json", dict)
    try:
        reviewed = json.loads(basefile.read(PROP_FINDINGS, True))
    except (basefile.BaseFileError, ValueError):
        reviewed = []
    known = {(x.get("suite"), x.get("property")): x for x in _items(reviewed)}
    rows = []
    for f in _items(d, "findings"):
        s, p = _str(f.get("suite")), _str(f.get("property"))
        k = known.get((s, p), {})
        rows.append([s, p, "known" if f.get("baselined") is True else "new",
                     _str(k.get("deferred")), _str(k.get("review_by"))])
    rows.sort(key=lambda r: (r[2] != "new", r[0] or "", r[1] or ""))
    stale = sorted([_str(x.get("suite")), _str(x.get("property"))] for x in _items(d, "stale_baseline"))
    return [table("Findings", ("Suite", "Property", "Finding", "Deferred target", "Review by"), rows),
            table("Baseline entries no longer found", ("Suite", "Property"), stale)]


def _formal(res, qa):
    d = _detail(qa, "formal/report.json", list)
    rows = []
    for m in _items(d):
        # a failing model shows the invariant and the trace length only, never the trace
        rows.append([_str(m.get("protocol")), _num(m.get("distinct")), _num(m.get("depth")), _num(m.get("seconds")),
                     _str(m.get("mc")), _str(m.get("mc_violated")), _str(m.get("broken")),
                     _str(m.get("broken_invariant")), _num(m.get("broken_trace_steps"))])
    rows.sort(key=lambda r: (r[4] == "pass", r[0] or ""))
    return [table("Models", ("Protocol", "Distinct states", "Depth", "Seconds", "Model holds",
                             "Violated invariant", "Planted bug", "Bug invariant", "Trace steps"), rows)]


def _metric_rows(res, names):
    m = res.get("metrics") or {}
    return [[n, m[n]] for n in names if n in m]


def sec_dast(res, qa):
    # severity counts and coverage figures only (FR-013, clarification 2026-12-15)
    sev = ("high", "medium", "low", "info", "suppressed", "authz_high")
    return [table("Findings by severity", ("Severity", "Count"), _metric_rows(res, sev))]


def sec_sql(res, qa):
    sites = _items(_detail(qa, "sql/sites.json", list))
    per = {}
    for x in sites:
        f = _str(x.get("file"))
        c = per.setdefault(f, {"in-home": 0, "outside-home": 0, "formatted": 0, "baselined": 0, "n": 0})
        c["n"] += 1
        if x.get("status") in c:
            c[x["status"]] += 1
    rows = sorted(([f, c["n"], c["in-home"], c["outside-home"], c["formatted"], c["baselined"]]
                   for f, c in per.items()), key=lambda r: (-(r[3] + r[4]), -r[5], -r[1], r[0] or ""))
    return [table("SQL sites per file", ("File", "Sites", "In home", "Outside home", "Formatted", "Baselined"),
                  rows, 20, "sql")]


def sec_sql_owners(res, qa):
    rows = _items(_detail(qa, "sql/owners.json", list))
    per = {}
    for x in rows:
        if x.get("kind") != "foreign-write":
            continue
        t = per.setdefault(_str(x.get("table")), {"n": 0, "mods": set(), "ops": set()})
        t["n"] += 1
        if _str(x.get("module")):
            t["mods"].add(x["module"])
        if _str(x.get("op")):
            t["ops"].add(x["op"])
    out = sorted(([t, v["n"], ", ".join(sorted(v["mods"])), ", ".join(sorted(v["ops"]))] for t, v in per.items()),
                 key=lambda r: (-r[1], r[0] or ""))
    unparsed = sorted(([_str(x.get("file")), _num(x.get("line"))] for x in rows if x.get("kind") == "unparsed"),
                      key=lambda r: (r[0] or "", r[1] or 0))
    return [table("Foreign writes per table", ("Table", "Writes", "Writing modules", "Operations"), out, 20, "sql"),
            table("SQL text the parser could not read", ("File", "Line"), unparsed, 20, "sql")]


def sec_config(res, qa):
    d = _detail(qa, "sql/config.json", dict)
    by_line = lambda r: (r[0] or "", r[1] if isinstance(r[1], (int, float)) else 0)  # noqa: E731
    new = sorted(([_str(x.get("file")), _num(x.get("line"))] for x in _items(d, "new_reads")), key=by_line)
    stale = sorted(([_str(x.get("file")), _num(x.get("occurrence"))] for x in _items(d, "stale")), key=by_line)
    undoc = sorted([_str(x.get("var")), ", ".join(g for g in x.get("missing_from") or [] if isinstance(g, str))
                    if isinstance(x.get("missing_from"), list) else _str(x.get("missing_from"))]
                   for x in _items(d, "undocumented"))
    unused = sorted([v] for v in (d.get("unused_exempt") or []) if isinstance(v, str))
    return [table("New environment reads outside config.py", ("File", "Line"), new, 50, "sql"),
            table("Undocumented variables", ("Variable", "Missing from"), undoc, 50),
            table("Baseline reads no longer found", ("File", "Occurrence"), stale, 50),
            table("Unused documentation exemptions", ("Variable",), unused, 50)]


SECTIONS = {"cov-py": sec_cov_py, "cov-web": sec_cov_web, "prop": sec_prop, "formal": _formal,
            "formal-deep": _formal, "dast": sec_dast, "sql": sec_sql, "sql-owners": sec_sql_owners,
            "config": sec_config}


# ---------------------------------------------------------------- build

def load_results(qa: Path):
    """Return {method: result}; an invalid file becomes a skip row, never its content."""
    rows, bad = {}, 0
    for p in sorted(qa.glob("qa-result-*.json")):
        name = p.name[len("qa-result-"):-len(".json")]
        obj = _load_json(p)
        try:
            result.validate(obj)
            if obj["method"] != name or name in rows:
                raise result.ResultError("name")
        except (result.ResultError, TypeError):
            if name in result.METHODS:
                rows[name] = {"method": name, "status": "skip", "headline": "invalid result", "invalid": True}
            else:
                bad += 1
            continue
        rows[name] = obj
    return rows, bad


def _delta_baseline(res):
    if res.get("invalid") or res.get("baseline") is None:
        return None
    m = res.get("metrics") or {}
    if _num(m.get("delta")) is not None:
        return round(m["delta"], 2)
    if _num(m.get("line")) is not None:
        return round(m["line"] - res["baseline"], 2)
    return None


def _run_info(rows):
    env = os.environ
    trigger = env.get("GITHUB_EVENT_NAME", "local")
    if trigger not in ("pull_request", "push", "schedule", "workflow_dispatch"):
        trigger = "local"
    ref = env.get("GITHUB_HEAD_REF") or env.get("GITHUB_REF_NAME")
    if not ref:
        try:
            ref = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, capture_output=True,
                                 text=True).stdout.strip()
        except OSError:
            ref = ""
    commits = [r["commit"] for r in rows.values() if not r.get("invalid")]
    commit = env.get("GITHUB_SHA") or (commits[0] if commits else "0" * 40)
    run_id = env.get("GITHUB_RUN_ID", "")
    url = None
    if run_id.isdigit() and env.get("GITHUB_REPOSITORY"):
        url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env['GITHUB_REPOSITORY']}/actions/runs/{run_id}"
    return {"id": int(run_id) if run_id.isdigit() else 0, "url": url, "trigger": trigger,
            "ref": ref or "local", "commit": commit,
            "started": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def _load_main(qa: Path):
    """The latest successful main report (report_fetch.sh), or (None, reason)."""
    d = qa / "report-main"
    data = _load_json(d / "report.json")
    if isinstance(data, dict) and data.get("v") == 1 and isinstance(data.get("overview"), list):
        return data, None
    if (d / "report.json").exists():
        return None, "main report malformed"
    reason = None
    try:
        reason = (d / "reason").read_text(encoding="utf-8").strip()[:80]
    except OSError:
        pass
    return None, reason or "no main report fetched"


# Columns that name a row in a keyed list (default: the first column).
KEY_COLUMNS = {"Findings": 2, "Baseline entries no longer found": 2}


def _compare(data, main):
    """Fill overview delta_main and table vs_main from the main report (data-model Comparison)."""
    mrows = {r.get("method"): r for r in main.get("overview", []) if isinstance(r, dict)}
    for r in data["overview"]:
        a, b = r.get("value"), _num((mrows.get(r["method"]) or {}).get("value"))
        r["delta_main"] = round(a - b, 2) if a is not None and b is not None else None
    mtables = {}
    for s in main.get("sections", []) if isinstance(main.get("sections"), list) else []:
        for t in s.get("tables", []) if isinstance(s, dict) and isinstance(s.get("tables"), list) else []:
            if isinstance(t, dict):
                mtables[(s.get("method"), t.get("title"))] = t
    for s in data["sections"]:
        for t in s["tables"]:
            m = mtables.get((s["method"], t["title"]))
            # keyed lists only, and only when neither list was cut: a cut list would miscount
            if (not m or t["title"] == "Figures" or t["total"] != t["shown"]
                    or m.get("total") != m.get("shown") or not isinstance(m.get("rows"), list)):
                continue
            n = KEY_COLUMNS.get(t["title"], 1)
            mine = {tuple(r[:n]) for r in t["rows"]}
            theirs = {tuple(r[:n]) for r in m["rows"] if isinstance(r, list)}
            t["vs_main"] = {"added": len(mine - theirs), "removed": len(theirs - mine)}


def build(qa: Path, workflow: str):
    rows, bad = load_results(qa)
    if bad:
        log(f"{bad} result file(s) with an unknown name ignored")
    ordered = [rows[m] for m in result.METHODS if m in rows]
    overview, sections = [], []
    for r in ordered:
        m = r["method"]
        val = None if r.get("invalid") or m not in PRIMARY else _num((r.get("metrics") or {}).get(PRIMARY[m]))
        overview.append({"method": m, "label": summary.LABELS.get(m, m), "status": r["status"],
                         "headline": r["headline"], "value": val, "delta_baseline": _delta_baseline(r),
                         "delta_main": None})
        if r.get("invalid"):
            sections.append({"method": m, "available": False, "reason": "invalid result file", "tables": []})
            continue
        sec = {"method": m, "available": True, "tables": []}
        if m in SECTIONS:
            try:
                sec["tables"] = SECTIONS[m](r, qa)
            except Unavailable as e:
                sec.update(available=False, reason=str(e))
        sec["tables"].append(_figures(r))
        sections.append(sec)
    worst = [r["status"] for r in ordered if r["status"] != "skip"]
    status = "fail" if "fail" in worst else "warn" if "warn" in worst else "pass" if worst else "skip"
    data = {"v": 1, "workflow": workflow, "run": _run_info(rows), "status": status, "overview": overview,
            "sections": sections, "debt": {"targets": [], "files": [], "overdue": []},
            "compare": {"main_run": None, "main_date": None, "reason": None}, "withheld": 0}
    main, reason = _load_main(qa)
    if main:
        mr = main.get("run") if isinstance(main.get("run"), dict) else {}
        data["compare"] = {"main_run": mr.get("url") if isinstance(mr.get("url"), str) else None,
                           "main_date": (mr.get("started") or "")[:10] if isinstance(mr.get("started"), str) else None,
                           "reason": None}
        _compare(data, main)
    else:
        data["compare"]["reason"] = reason
    return data


# ---------------------------------------------------------------- allowlist (research R3)

class Checker:
    """A small JSON Schema subset: the keywords report-data.schema.json uses."""

    def __init__(self, schema):
        self.root = schema
        self.withheld = 0

    def _resolve(self, s):
        while "$ref" in s:
            s = self.root["$defs"][s["$ref"].split("/")[-1]]
        return s

    def ok(self, v, s) -> bool:
        """True when v matches s. Never changes v."""
        s = self._resolve(s)
        if "anyOf" in s:
            return any(self.ok(v, x) for x in s["anyOf"])
        if "oneOf" in s:
            return sum(self.ok(v, x) for x in s["oneOf"]) == 1
        if "const" in s and v != s["const"]:
            return False
        if "enum" in s and v not in s["enum"]:
            return False
        t = s.get("type")
        if t is not None and not any(self._type(v, x) for x in (t if isinstance(t, list) else [t])):
            return False
        if isinstance(v, str):
            if "maxLength" in s and len(v) > s["maxLength"]:
                return False
            if "pattern" in s and not re.search(s["pattern"], v):
                return False
            if not safe(v):
                return False
        if _num(v) is not None:
            if "minimum" in s and v < s["minimum"]:
                return False
            if "maximum" in s and v > s["maximum"]:
                return False
        if isinstance(v, dict) and (s.get("properties") or s.get("required")):
            if any(k not in v for k in s.get("required", [])):
                return False
            props = s.get("properties", {})
            if s.get("additionalProperties") is False and any(k not in props for k in v):
                return False
            return all(self.ok(v[k], props[k]) for k in v if k in props)
        if isinstance(v, list) and "items" in s:
            if "maxItems" in s and len(v) > s["maxItems"]:
                return False
            return all(self.ok(x, s["items"]) for x in v)
        return True

    @staticmethod
    def _type(v, t):
        return {"null": v is None, "boolean": isinstance(v, bool), "string": isinstance(v, str),
                "object": isinstance(v, dict), "array": isinstance(v, list),
                "integer": isinstance(v, int) and not isinstance(v, bool),
                "number": _num(v) is not None}[t]

    def clean(self, v, s):
        """Return v with every refused leaf replaced by WITHHELD (or dropped), counting each."""
        s = self._resolve(s)
        if self.ok(v, s):
            return v
        if isinstance(v, dict) and isinstance(s.get("properties"), dict):
            props = s["properties"]
            out = {}
            for k, x in v.items():
                if k in props:
                    out[k] = self.clean(x, props[k])
                else:
                    self.withheld += 1           # unknown field: dropped, counted
            return out
        if isinstance(v, list) and "items" in s:
            return [self.clean(x, s["items"]) for x in v]
        for alt in s.get("anyOf", []) + s.get("oneOf", []):
            a = self._resolve(alt)
            if isinstance(v, list) and "items" in a or isinstance(v, dict) and "properties" in a:
                return self.clean(v, a)
        self.withheld += 1
        return WITHHELD if isinstance(v, str) or v is None else None


def safe(v: str) -> bool:
    if _RUNURL.match(v):
        return True
    if any(p.search(v) for p in SECRET):
        return False
    return not any(re.search(r"[a-z]", t) and re.search(r"[A-Z]", t) and re.search(r"[0-9]", t)
                   for t in _TOKEN.findall(v))


def check(data):
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    c = Checker(schema)
    out = c.clean(data, schema)
    out["withheld"] = c.withheld
    return out


# ---------------------------------------------------------------- render

ICONS = summary.ICONS


def _status(s):
    return f"{ICONS.get(s, '')} {s}"


def _signed(v):
    if v is None:
        return "—"
    return f"{MINUS if v < 0 else '+'}{abs(v):g}"


def _cell(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def _anchor(label):
    return re.sub(r"[^a-z0-9 -]", "", label.lower()).replace(" ", "-")


def _label(m):
    return summary.LABELS.get(m, m)


def _head(data):
    r, c = data["run"], data["compare"]
    title = (f"Quality report · {data['workflow']} · {r['trigger']} · {r['ref']} · {r['commit'][:7]} · "
             f"{_status(data['status'])}")
    when = r["started"].replace("T", " ").replace("Z", " UTC")
    run = f"Run {r['id']}" if r["id"] else "Local run"
    if c["main_run"]:
        cmp_ = f"compared with main run {c['main_run'].rsplit('/', 1)[-1]} ({c['main_date']})"
    else:
        cmp_ = f"no main report to compare with ({c['reason']})"
    return title, f"{run} · {when} · {cmp_}"


def _md_table(cols, rows):
    esc = lambda v: _cell(v).replace("|", "\\|")  # noqa: E731
    out = ["| " + " | ".join(esc(c) for c in cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join(esc(v) for v in r) + " |" for r in rows]
    return out


def _md_overview(data):
    rows = [[f"[{r['label']}](#{_anchor(r['label'])})", _status(r["status"]), r["headline"],
             _signed(r.get("delta_baseline")), _signed(r.get("delta_main"))] for r in data["overview"]]
    return _md_table(("Check", "Status", "Result", "vs baseline", "vs main"), rows)


def _vs(t):
    v = t.get("vs_main")
    return f" (vs main: +{v['added']} / {MINUS}{v['removed']})" if v else ""


def _md_section(s):
    out = [f"## {_label(s['method'])}", ""]
    if not s["available"]:
        out += [f"Detail not available: {s.get('reason') or 'unknown'}", ""]
    for t in s["tables"]:
        if not t["rows"]:
            out += [f"**{t['title']}**: none.", ""]
            continue
        body = _md_table(t["columns"], t["rows"])
        if t["total"] > t["shown"]:
            where = f" (full list in artifact `{t['artifact']}`)" if t.get("artifact") else ""
            body.append("| … and " + f"{t['total'] - t['shown']} more{where}" + " |" + " |" * (len(t["columns"]) - 1))
        if t["shown"] > MD_FOLD:
            out += [f"<details><summary>{t['title']} ({t['total']}){_vs(t)}</summary>", ""] + body + ["", "</details>", ""]
        else:
            out += [f"**{t['title']}**{_vs(t)}", ""] + body + [""]
    return out


FOOTER = "Public-safe report: counts, paths, lines and names only. Sealed detail stays in sealed artifacts."


def render_md(data):
    title, sub = _head(data)
    out = [f"# {title}", sub, "", "## Overview", ""] + _md_overview(data) + [""]
    for s in data["sections"]:
        out += _md_section(s)
    out += ["---", f"{FOOTER} {VERSION}.", ""]
    return "\n".join(out)


def render_comment(data):
    title, sub = _head(data)
    r = data["run"]
    last = f"Full report: artifact `qa-report` of run {r['url'] or 'local'}."
    head = ["<!-- qa-report -->", f"# {title}", sub, ""] + _md_overview(data) + [""]
    secs = []
    for s in data["sections"]:
        inner = _md_section(s)[2:]
        secs += [f"<details><summary>{_label(s['method'])}</summary>", ""] + inner + ["</details>", ""]
    full = "\n".join(head + secs + [last, ""])
    if len(full.encode("utf-8")) <= COMMENT_MAX:
        return full
    # cut whole blocks only: keep header and overview, then the last line
    return "\n".join(head + ["Method detail is too long for a comment.", "", last, ""])


CSS = """body{font:16px/1.5 system-ui,sans-serif;color:#1f2328;background:#fff;max-width:72rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.5rem}h2{font-size:1.25rem;margin-top:2rem;border-bottom:1px solid #d0d7de}
table{border-collapse:collapse;margin:.5rem 0 1.5rem;width:100%}caption{text-align:left;font-weight:600;padding:.25rem 0}
th,td{border:1px solid #d0d7de;padding:.25rem .5rem;text-align:left;vertical-align:top;overflow-wrap:anywhere}
th{background:#f6f8fa}.more{font-style:italic}.sub{color:#424a53}
@media print{body{margin:0;max-width:none;font-size:11px}h2{break-after:avoid}}"""


def _h(v):
    return html.escape(_cell(v), quote=True)


def _html_table(caption, cols, rows, more=None):
    out = [f"<table><caption>{html.escape(caption)}</caption><thead><tr>"]
    out += [f'<th scope="col">{html.escape(c)}</th>' for c in cols]
    out.append("</tr></thead><tbody>")
    for r in rows:
        out.append("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>")
    if more:
        out.append(f'<tr><td class="more" colspan="{len(cols)}">{html.escape(more)}</td></tr>')
    out.append("</tbody></table>")
    return "".join(out)


def render_html(data):
    title, sub = _head(data)
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body>",
           f"<h1>{html.escape(title)}</h1>", f'<p class="sub">{html.escape(sub)}</p>', "<h2>Overview</h2>"]
    rows = [[f'<a href="#{html.escape(r["method"])}">{html.escape(r["label"])}</a>', html.escape(_status(r["status"])),
             html.escape(r["headline"]), html.escape(_signed(r.get("delta_baseline"))),
             html.escape(_signed(r.get("delta_main")))] for r in data["overview"]]
    out.append(_html_table("One row per method result", ("Check", "Status", "Result", "vs baseline", "vs main"), rows))
    for s in data["sections"]:
        out.append(f'<h2 id="{html.escape(s["method"])}">{html.escape(_label(s["method"]))}</h2>')
        if not s["available"]:
            out.append(f"<p>Detail not available: {html.escape(s.get('reason') or 'unknown')}</p>")
        for t in s["tables"]:
            if not t["rows"]:
                out.append(f"<p><strong>{html.escape(t['title'])}</strong>: none.</p>")
                continue
            more = None
            if t["total"] > t["shown"]:
                more = f"… and {t['total'] - t['shown']} more"
                if t.get("artifact"):
                    more += f" (full list in artifact {t['artifact']})"
            out.append(_html_table(t["title"] + _vs(t), t["columns"], [[_h(c) for c in r] for r in t["rows"]], more))
    out += [f"<hr><p>{html.escape(FOOTER)} {VERSION}.</p>", "</body></html>", ""]
    return "\n".join(out)


def write(data, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    files = {"report.json": json.dumps(data, indent=1, ensure_ascii=False) + "\n", "report.md": render_md(data),
             "report.html": render_html(data), "comment.md": render_comment(data)}
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
    return {n: len(t.encode("utf-8")) for n, t in files.items()}


def run(qa: Path, workflow: str, out: Path, keep_withheld=False, quiet=False):
    """Build, check, write. Return (exit code, checked data)."""
    data = check(build(qa, workflow))
    if data["withheld"] and not keep_withheld:
        if not quiet:
            log(f"{data['withheld']} value(s) refused by the allowlist; nothing written")
        return 1, data
    sizes = write(data, out)
    if quiet:
        return 0, data
    log(f"{len(data['overview'])} methods · {len(data['sections'])} sections · "
        f"{sum(len(t['rows']) for s in data['sections'] for t in s['tables'])} rows · withheld {data['withheld']}")
    for n, size in sizes.items():
        print(f"report: {out / n} {size} bytes")
    return 0, data


# ---------------------------------------------------------------- cross-check (SC-003)

def cross_check(qa: Path, out: Path) -> int:
    data = _load_json(out / "report.json")
    if not isinstance(data, dict):
        log("cross-check: report.json not found")
        return 2
    rows, _ = load_results(qa)
    diffs, checked = 0, 0

    def same(a, b):
        nonlocal diffs, checked
        checked += 1
        if a != b:
            diffs += 1

    secs = {s["method"]: s for s in data["sections"]}
    for r in data["overview"]:
        res = rows.get(r["method"], {})
        same(r["status"], res.get("status"))
        same(r["headline"], res.get("headline"))
        if res.get("invalid"):
            continue
        m = res.get("metrics") or {}
        if r["method"] in PRIMARY:
            same(r["value"], _num(m.get(PRIMARY[r["method"]])))
        fig = {t["title"]: t for t in secs.get(r["method"], {}).get("tables", [])}.get("Figures")
        same({k: v for k, v in (fig or {"rows": []})["rows"]}, m)
    tab = lambda m, title: {t["title"]: t for t in secs.get(m, {}).get("tables", [])}.get(title)  # noqa: E731
    sites = _load_json(qa / "sql" / "sites.json")
    if isinstance(sites, list) and tab("sql", "SQL sites per file"):
        same(tab("sql", "SQL sites per file")["total"], len({x.get("file") for x in sites}))
        same((rows.get("sql", {}).get("metrics") or {}).get("sites"), len(sites))
    owners = _load_json(qa / "sql" / "owners.json")
    if isinstance(owners, list) and tab("sql-owners", "Foreign writes per table"):
        fw = [x for x in owners if x.get("kind") == "foreign-write"]
        same(tab("sql-owners", "Foreign writes per table")["total"], len({x.get("table") for x in fw}))
        same((rows.get("sql-owners", {}).get("metrics") or {}).get("foreign_writes"), len(fw))
    prop = _load_json(qa / "prop" / "report.json")
    if isinstance(prop, dict) and tab("prop", "Findings"):
        same(tab("prop", "Findings")["total"], len(prop.get("findings") or []))
        same((rows.get("prop", {}).get("metrics") or {}).get("findings"), len(prop.get("findings") or []))
    for m in ("formal", "formal-deep"):
        rep = _load_json(qa / "formal" / "report.json")
        if isinstance(rep, list) and tab(m, "Models"):
            same(tab(m, "Models")["total"], len(rep))
            same((rows.get(m, {}).get("metrics") or {}).get("models"), len(rep))
    for m, rel in (("cov-py", "cov/report-py.json"), ("cov-web", "cov/web/report-web.json")):
        d = _load_json(qa / rel)
        t = tab(m, "Largest drops against the baseline")
        if isinstance(d, dict) and t:
            same(t["total"], len(d.get("drops") or []))
            area = (tab(m, "Coverage by area") or {"rows": [[None, None]]})["rows"][0]
            same(area[1], (rows.get(m, {}).get("metrics") or {}).get("line"))
    cfg = _load_json(qa / "sql" / "config.json")
    if isinstance(cfg, dict) and tab("config", "New environment reads outside config.py"):
        m = rows.get("config", {}).get("metrics") or {}
        same(tab("config", "New environment reads outside config.py")["total"], m.get("env_new"))
        same(tab("config", "Undocumented variables")["total"], m.get("undocumented"))
    log(f"cross-check: {checked} figures compared · {diffs} differ")
    return 1 if diffs else 0


# ---------------------------------------------------------------- self-test (T008)

def _self_test_compare(qa: Path, out: Path) -> int:
    """Use this build as the main report, change two figures, rebuild, check the deltas."""
    main = json.loads((out / "report.json").read_text(encoding="utf-8"))
    main["run"]["url"] = "https://github.com/example/repo/actions/runs/7"
    for r in main["overview"]:
        if r["method"] == "sql":
            r["value"] -= 3                      # this run has 3 sites more
    for s in main["sections"]:
        for t in s["tables"]:
            if t["title"] == "Findings":
                t["rows"] = t["rows"][:2] + [["old_prop", "prop_gone", "known", None, None]]
                t["total"] = t["shown"] = 3      # one new key, one removed key
    (qa / "report-main").mkdir(exist_ok=True)
    (qa / "report-main" / "report.json").write_text(json.dumps(main), encoding="utf-8")
    rc, data = run(qa, "qa", out, quiet=True)
    sql = [r for r in data["overview"] if r["method"] == "sql"][0]
    find = [t for s in data["sections"] for t in s["tables"] if t["title"] == "Findings"][0]
    bad = rc or data["compare"]["main_run"] is None or sql["delta_main"] != 3 \
        or find["vs_main"] != {"added": 1, "removed": 1}
    if bad:
        log("self-test: comparison with the main report differs")
    return 1 if bad else 0


def self_test() -> int:
    expected = _load_json(SELFTEST / "expected.json")
    if not isinstance(expected, dict):
        log("self-test: expected.json not found")
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        qa = Path(tmp) / "qa"
        shutil.copytree(SELFTEST / "qa", qa)
        out = Path(tmp) / "out"
        rc, data = run(qa, "qa", out, quiet=True)
        if rc:
            return 1
        got = {"status": data["status"], "overview": [r["method"] for r in data["overview"]],
               "sections": {s["method"]: {"available": s["available"],
                                          "tables": {t["title"]: [t["total"], t["shown"]] for t in s["tables"]}}
                            for s in data["sections"]}}
        diffs = 0
        for k in ("status", "overview"):
            if got[k] != expected[k]:
                diffs += 1
                log(f"self-test: {k} differs")
        for m, want in expected["sections"].items():
            have = got["sections"].get(m)
            if have is None or have["available"] != want["available"]:
                diffs += 1
                log(f"self-test: section {m} missing or availability differs")
                continue
            for title, tw in want["tables"].items():
                if have["tables"].get(title) != tw:
                    diffs += 1
                    log(f"self-test: {m} / {title}: expected {tw}, got {have['tables'].get(title)}")
        md = (out / "report.md").read_text(encoding="utf-8")
        page = (out / "report.html").read_text(encoding="utf-8")
        comment = (out / "comment.md").read_text(encoding="utf-8")
        for what, bad in (("html script", "<script" in page), ("html link", "<link" in page),
                          ("html image", "<img" in page), ("html lang", 'lang="en"' not in page),
                          ("html caption", "<caption>" not in page),
                          ("comment marker", not comment.startswith("<!-- qa-report -->\n")),
                          ("comment size", len(comment.encode("utf-8")) > COMMENT_MAX),
                          ("cut row", "and 5 more (full list in artifact `coverage-backend`)" not in md)):
            if bad:
                diffs += 1
                log(f"self-test: {what} check failed")
        diffs += cross_check(qa, out)
        diffs += _self_test_compare(qa, out)
    log(f"self-test: {'ok' if not diffs else f'{diffs} difference(s)'}")
    return 1 if diffs else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the public-safe QA report.")
    ap.add_argument("--dir", default=str(result.QA_DIR))
    ap.add_argument("--workflow", default="qa", choices=("qa", "qa-weekly"))
    ap.add_argument("--out", help="output folder (default: DIR/report)")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--cross-check", metavar="DIR", help="compare report figures with the results in DIR")
    ap.add_argument("--keep-withheld", action="store_true", help=argparse.SUPPRESS)  # leak check only
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    if a.cross_check:
        return cross_check(Path(a.cross_check), Path(a.out or Path(a.cross_check) / "report"))
    qa = Path(a.dir)
    if not qa.is_dir():
        log("results folder not found")
        return 2
    rc, _ = run(qa, a.workflow, Path(a.out or qa / "report"), a.keep_withheld)
    return rc


if __name__ == "__main__":
    sys.exit(main())
