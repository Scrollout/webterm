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


def sec_fuzz(res, qa):
    # counts only, plus open triage issues by number: never a suite next to a crash (FR-013)
    nums = _load_json(qa / "fuzz" / "triage.json")
    if not isinstance(nums, list):
        raise Unavailable("open triage issues not fetched")
    rows = sorted([f"#{n}"] for n in nums if isinstance(n, int) and not isinstance(n, bool) and n > 0)
    return [table("Open triage issues", ("Issue",), rows)]


def sec_mut(res, qa):
    d = _detail(qa, "mut/report.json", dict)        # never the *.jsonl files (diffs)
    mods, surv = [], {}
    for mod, m in d.items():
        if not isinstance(m, dict):
            continue
        sv = _items(m, "survivors")
        mods.append([_str(mod), _num(m.get("score")), _num(m.get("baseline")), _num(m.get("killed")),
                     _num(m.get("survived")), _num(m.get("equivalent")), _num(m.get("timeout")),
                     _num(m.get("not_run")), sum(x.get("deferred") is True for x in sv), _str(m.get("status"))])
        for x in sv:
            surv.setdefault(_str(x.get("file")), []).append([_num(x.get("line")), _str(x.get("operator"))])
    mods.sort(key=lambda r: (r[1] is None, r[1] if r[1] is not None else 0, r[0] or ""))
    rows, total = [], sum(len(v) for v in surv.values())
    for f in sorted(surv, key=lambda f: f or "")[:20]:              # 20 files, 30 lines each
        for line, op in sorted(surv[f], key=lambda r: (r[0] or 0, r[1] or ""))[:30]:
            rows.append([f, line, op])
    t = table("Surviving mutants", ("File", "Line", "Operator"), rows, artifact="mut")
    t["total"] = total
    return [table("Modules", ("Module", "Score %", "Baseline %", "Killed", "Survived", "Equivalent", "Timeout",
                              "Not run", "Deferred", "Status"), mods), t]


def sec_deps(res, qa):
    d = _detail(qa, "deps/report.json", dict)
    order = ("critical", "high", "medium", "low", "unknown")
    rows = [[_str(f.get("severity")), _str(f.get("ecosystem")), _str(f.get("package")), _str(f.get("version")),
             _str(f.get("fixed_in"))] for f in _items(d, "findings")]
    rows.sort(key=lambda r: (order.index(r[0]) if r[0] in order else 9, r[1] or "", r[2] or ""))
    supp = sorted([_str(x.get("ecosystem")), _str(x.get("package")), _str(x.get("id")), _str(x.get("review_by"))]
                  for x in _items(d, "suppressed"))
    return [table("Vulnerable packages", ("Severity", "Ecosystem", "Package", "Version", "Fixed in"), rows, 20, "deps"),
            table("Suppressed advisories (reviewed)", ("Ecosystem", "Package", "Advisory", "Review by"), supp)]


SEV_ORDER = ("critical", "high", "medium", "low", "unknown")


def sec_sast(res, qa):
    # counts per rule and file only: no line, no code (spec 003 FR-016)
    d = _detail(qa, "sast/report.json", dict)
    rows = [[_str(g.get("severity")), _str(g.get("rule")), _str(g.get("class")), _str(g.get("file")),
             _num(g.get("new")), _num(g.get("baselined"))] for g in _items(d, "groups")]
    rows.sort(key=lambda r: (-(r[4] or 0), SEV_ORDER.index(r[0]) if r[0] in SEV_ORDER else 9, r[1] or "", r[3] or ""))
    return [table("Findings by rule and file", ("Severity", "Rule", "Class", "File", "New", "Baselined"),
                  rows, 25, "sast")]


def sec_sca(res, qa):
    d = _detail(qa, "sca/report.json", dict)
    rows = [[_str(f.get("severity")), _str(f.get("ecosystem")), _str(f.get("package")), _str(f.get("version")),
             _str(f.get("id")), _str(f.get("fixed_in")) or "no fix yet", "yes" if f.get("suppressed") is True else "no"]
            for f in _items(d, "findings")]
    rows.sort(key=lambda r: (r[6] == "yes", SEV_ORDER.index(r[0]) if r[0] in SEV_ORDER else 9,
                             r[5] == "no fix yet", r[1] or "", r[2] or "", r[4] or ""))
    scans = d.get("scans") if isinstance(d.get("scans"), dict) else {}
    return [table("Vulnerable packages", ("Severity", "Ecosystem", "Package", "Version", "Advisory", "Fixed in",
                                          "Suppressed"), rows, 25, "sca-report"),
            table("What was scanned", ("Scan", "State"),
                  [[k, _str(scans.get(k))] for k in ("pip", "npm", "npm_dev", "image") if _str(scans.get(k))])]


SECTIONS = {"cov-py": sec_cov_py, "cov-web": sec_cov_web, "prop": sec_prop, "formal": _formal,
            "formal-deep": _formal, "dast": sec_dast, "sql": sec_sql, "sql-owners": sec_sql_owners,
            "config": sec_config, "fuzz": sec_fuzz, "mut": sec_mut, "deps": sec_deps,
            "sast": sec_sast, "sca": sec_sca}


# ---------------------------------------------------------------- debt (FR-014, research R6)

FIX = "tests/fixtures/quality/"
# fixture -> (key of one entry, rendered as text). Keys per research R6.
DEBT_FILES = {
    "deferred-targets.json": lambda e: e.get("target"),
    "sql-baseline.json": lambda e: f"{e.get('file')}:{e.get('rule')}:{str(e.get('line_sha'))[:12]}:{e.get('occurrence')}",
    "config-baseline.json": lambda e: f"{e.get('file')}:{str(e.get('line_sha'))[:12]}:{e.get('occurrence')}",
    "prop-findings.json": lambda e: f"{e.get('suite')}.{e.get('property')}",
    "mutation-equivalents.json": lambda e: e.get("key"),
    "dast-suppressions.json": lambda e: e.get("rule"),
    "api-contract-baseline.json": lambda e: f"{e.get('operation')} {e.get('check')} {e.get('account')}",
    "coverage-incompatible.json": lambda e: e.get("suite"),
    "deps-suppressions.json": lambda e: f"{e.get('package')} {e.get('id')}",
}
NOT_SHOWN = "text not shown (see the fixture)"


def _history_ref():
    base = os.environ.get("GITHUB_BASE_REF", "").strip()
    return f"origin/{base}" if base and re.match(r"^[A-Za-z0-9._/-]+$", base) else "HEAD"


def _git(repo: Path, *args):
    try:
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None


def first_seen(repo: Path, ref: str, path: str, keyfn):
    """{key: first commit date} over the history of path on ref; None without full history.

    One `git log` per file, then each version is parsed as JSON: entries span several
    lines, so matching keys in diff lines would miss them.
    """
    sh = _git(repo, "rev-parse", "--is-shallow-repository")
    if sh is None or sh.returncode != 0 or sh.stdout.strip() != "false":
        return None
    log = _git(repo, "log", "--reverse", "--format=%H %cs", ref, "--", path)
    if log is None or log.returncode != 0:
        return None
    seen = {}
    for line in log.stdout.splitlines():
        sha, day = line.split()
        show = _git(repo, "show", f"{sha}:{path}")
        try:
            entries = json.loads(show.stdout) if show and show.returncode == 0 else []
        except ValueError:
            continue
        for e in entries if isinstance(entries, list) else []:
            k = keyfn(e) if isinstance(e, dict) else None
            if isinstance(k, str):
                seen.setdefault(k, day)
    return seen


def _reviewed(text, n=300):
    """Reviewed fixture text, one line, cut to n; refused shapes are replaced, not leaked."""
    if not isinstance(text, str) or not text.strip():
        return None
    t = " ".join(text.split())
    t = t if len(t) <= n else t[:n - 1] + "…"
    return t if safe(t) and not re.search(r"[<>`]", t) else NOT_SHOWN


def _days(day, today):
    try:
        return (today - dt.date.fromisoformat(day)).days
    except (TypeError, ValueError):
        return None


def build_debt(stale, today, repo=ROOT, ref=None, read=None):
    """data-model Debt entry and per-file summary. stale: {fixture: count or None}."""
    ref = ref or _history_ref()
    read = read or (lambda name: basefile.read(FIX + name, True))
    targets, files, overdue = [], [], []
    for name, keyfn in DEBT_FILES.items():
        try:
            entries = json.loads(read(name))
        except (basefile.BaseFileError, ValueError, OSError):
            continue
        if not isinstance(entries, list):
            continue
        entries = [e for e in entries if isinstance(e, dict)]
        seen = first_seen(repo, ref, FIX + name, keyfn)
        ages = []
        for e in entries:
            key = keyfn(e)
            key = _reviewed(key, 80) if isinstance(key, str) else None
            age = _days((seen or {}).get(keyfn(e)), today) if seen is not None else None
            if age is not None:
                ages.append(age)
            rb = e.get("review_by") if isinstance(e.get("review_by"), str) \
                and re.match(r"^\d{4}-\d{2}-\d{2}$", e["review_by"]) else None
            late = rb is not None and rb < today.isoformat()
            entry = {"source": name, "key": key or NOT_SHOWN, "method": _str(e.get("method")),
                     "reason": _reviewed(e.get("reason")), "age_days": age, "review_by": rb, "overdue": late}
            if entry["method"] is None:
                del entry["method"]
            if entry["reason"] is None:
                entry["reason"] = NOT_SHOWN
            if name == "deferred-targets.json":
                targets.append(entry)
            if late:
                overdue.append(entry)
        files.append({"source": name, "entries": len(entries), "stale": stale.get(name),
                      "oldest_days": max(ages) if ages else None})
    targets.sort(key=lambda e: (-(e["age_days"] if e["age_days"] is not None else -1), e["key"]))
    overdue.sort(key=lambda e: (e["review_by"], e["source"], e["key"]))
    return {"targets": targets, "files": files, "overdue": overdue}


PRIORITY = {"high": 0, "medium": 1, "low": 2}
KIND_ORDER = {"product bug": 0, "test gap": 1, "design debt": 2}
METHOD_NAME = {"dast": "Live security scan", "prop": "Property tests", "formal": "Formal model",
               "sql": "SQL checks", "config": "Config checks", "fuzz": "Fuzzing", "mut": "Mutation tests",
               "sast": "Source code security scan", "sca": "Dependency scan"}


CLASS_WHAT = {"injection": "untrusted input could change a query or run as code",
              "path": "a file path could leave its intended folder",
              "deserialisation": "untrusted data could be turned into objects",
              "crypto": "weak or missing cryptography", "secret": "a secret in the code or in the logs",
              "subprocess": "a command could run with untrusted parts", "xss": "untrusted text could run as script in the browser",
              "other": "a risky pattern"}


def _sast_fixes():
    """Fix text per rule: sast-config.json (Bandit) and the Semgrep rule metadata."""
    try:
        import sastgate  # local import: only the findings rows need it
        cfg = json.loads((ROOT / sastgate.CONFIG).read_text(encoding="utf-8"))
        fixes = dict(cfg.get("fix") or {})
        fixes.update({k: v["fix"] for k, v in sastgate._rule_meta().items() if v.get("fix")})
        return fixes
    except (OSError, ValueError, ImportError):
        return {}


_CELL = []


def _part(v):
    """A detail-file value used inside a generated sentence: it must pass, on its own, every check a
    table cell passes (schema cell and the secret patterns). A path or token in the middle of a
    sentence would escape the start-of-value checks, so each part is checked before it is joined."""
    if not isinstance(v, str) or not v.strip():
        return None
    if not _CELL:
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        _CELL.append((Checker(schema), schema["$defs"]["cell"]))
    c, cell = _CELL[0]
    return v if safe(v) and c.ok(v, cell) and "/" not in v.replace("gateway/app/", "").replace("frontend/src/", "") \
        .replace("agent/", "") else None


def _file_part(v):
    return v if isinstance(v, str) and re.match(r"^(gateway/app|agent|frontend/src)/[A-Za-z0-9_./-]{1,200}$", v) \
        and ".." not in v and safe(v) else None


def method_findings(qa: Path):
    """Generated rows (spec 003 T023): C-nn per SAST rule and file, S-nn per open SCA advisory.
    SCA rows group the packages one advisory hits (an OS library is often split in several packages).
    Priority follows severity; an advisory without a fix drops one level, as nothing can be done yet."""
    rows = []
    sast = _load_json(qa / "sast" / "report.json")
    fixes = _sast_fixes()
    groups = sorted(_items(sast, "groups"), key=lambda g: (PRIORITY.get(g.get("severity"), 3), str(g.get("rule")),
                                                           str(g.get("file"))))
    for n, g in enumerate(groups, 1):
        sev, rule, file = g.get("severity"), _part(g.get("rule")), _file_part(g.get("file"))
        cls = g.get("class") if g.get("class") in CLASS_WHAT else "other"
        if sev not in PRIORITY or not rule or not file:
            continue
        cnt = (_num(g.get("new")) or 0) + (_num(g.get("baselined")) or 0)
        state = f"{_num(g.get('new')) or 0} new, {_num(g.get('baselined')) or 0} known (baselined)"
        rows.append([sev, "product bug",
                     f"{rule}: {CLASS_WHAT.get(cls, CLASS_WHAT['other'])} ({cnt} place{'s' if cnt != 1 else ''}; {state}).",
                     (fixes.get(rule) or "See the rule documentation.") + " Run task qa:sast to see the lines.",
                     METHOD_NAME["sast"], f"C-{n:02d}", f"{rule} in {file}", file,
                     f"Security weakness class: {cls}."])
    sca = _load_json(qa / "sca" / "report.json")
    adv = {}
    for f in _items(sca, "findings"):
        eco, vid, pkg = f.get("ecosystem"), _part(f.get("id")), _part(f.get("package"))
        if f.get("suppressed") is True or eco not in ("pip", "npm", "npm-dev", "image") or not vid or not pkg:
            continue
        k = (eco, vid, _part(f.get("version")), _part(f.get("fixed_in")))
        sev = f.get("severity") if f.get("severity") in SEV_ORDER else "unknown"
        a = adv.setdefault(k, {"sev": sev, "pk": [], "title": _part(f.get("title"))})
        a["pk"].append(pkg)
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "unknown": 4}
    keys = sorted(adv, key=lambda k: (k[3] is None, order.get(adv[k]["sev"], 5), k[0] or "", k[1]))
    lower = {"high": "medium", "medium": "low", "low": "low"}
    for n, k in enumerate(keys, 1):
        eco, vid, ver, fixed = k
        a = adv[k]
        sev = a["sev"]
        prio = "high" if sev in ("critical", "high") else "medium" if sev == "medium" else "low"
        if sev == "unknown" and fixed:
            prio = "high"
        if not fixed:
            prio = lower[prio]
        if eco == "npm-dev":  # build tool (FR-009a): not shipped, one level lower
            prio = lower[prio]
        pk = sorted(set(a["pk"]))
        where = f"{', '.join(pk[:6])}{' and ' + str(len(pk) - 6) + ' more' if len(pk) > 6 else ''} {ver or ''} ({eco})"
        fix = (f"Upgrade to {fixed}." if eco not in ("image", "npm-dev") else
               f"Upgrade the build tool to {fixed} in frontend/package.json." if eco == "npm-dev" else f"Rebuild the image with {fixed} or later.") if fixed \
            else "No fix released yet: keep the package; the weekly scan shows when a fix exists."
        title = re.sub(r"[<>`\n]", "'", a["title"] or "known vulnerability")[:200].rstrip(".")
        rows.append([prio, "product bug", f"{vid} ({sev}): {title}.", fix,
                     METHOD_NAME["sca"], f"S-{n:02d}", f"{vid} in {pk[0]}", where.strip(),
                     f"Known vulnerability in a frontend build tool (not shipped; runs on developer machines and in CI), severity {sev}."
                     if eco == "npm-dev" else f"Known vulnerability in a shipped package, severity {sev}."])
    return rows


def build_findings(read=None, qa=None):
    """Known problems in plain words (FR-021): deferred targets that carry priority, problem and fix."""
    read = read or (lambda name: basefile.read(FIX + name, True))
    try:
        entries = json.loads(read("deferred-targets.json"))
    except (basefile.BaseFileError, ValueError, OSError):
        entries = []
    rows = []
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict) or e.get("priority") not in PRIORITY or e.get("kind") not in KIND_ORDER:
            continue
        problem, fix = _reviewed(e.get("problem")), _reviewed(e.get("fix"))
        if not problem or not fix:
            continue
        fid = e.get("id") if isinstance(e.get("id"), str) and re.match(r"^[FGDCS]-\d{2,3}$", e["id"]) else None
        rows.append([e["priority"], e["kind"], problem, fix, METHOD_NAME.get(e.get("method"), _str(e.get("method"))),
                     fid, _reviewed(e.get("title"), 80), _reviewed(e.get("where")), _reviewed(e.get("impact"))])
    # one row per distinct problem: same problem and fix from several targets are merged
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: (PRIORITY[r[0]], KIND_ORDER[r[1]], r[5] or "", r[2])):
        if (r[2], r[3]) not in seen:
            seen.add((r[2], r[3]))
            out.append(r)
    # generated rows come after the reviewed ones, each in its own stable order (spec 003 T023)
    out += [r for r in method_findings(qa) if r[5] and re.match(r"^[CS]-\d{2,3}$", r[5])] if qa else []
    return table("What needs fixing", FINDING_COLS, out)


FINDING_COLS = ("Priority", "Kind", "Problem", "Fix", "Found by", "ID", "Title", "Where", "Impact")


def _stale_counts(rows, qa: Path):
    m = lambda k: (rows.get(k, {}).get("metrics") or {})  # noqa: E731
    cfg = _load_json(qa / "sql" / "config.json")
    return {"sql-baseline.json": m("sql").get("stale"),
            "config-baseline.json": len(cfg["stale"]) if isinstance(cfg, dict) and isinstance(cfg.get("stale"), list) else None,
            "prop-findings.json": m("prop").get("stale"),
            "api-contract-baseline.json": None, "dast-suppressions.json": None,
            "deps-suppressions.json": m("deps").get("suppressions_expired")}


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


STALE_DAYS = 8


def _weekly(qa: Path, today):
    """The "Latest weekly run" block (FR-008): the weekly report's overview, never its sections."""
    w = _load_json(qa / "report-weekly" / "report.json")
    if not isinstance(w, dict) or not isinstance(w.get("run"), dict) or not isinstance(w.get("overview"), list):
        return None
    url, started = w["run"].get("url"), w["run"].get("started")
    if not isinstance(url, str) or not isinstance(started, str):
        return None
    day = started[:10]
    age = _days(day, today)
    rows = [{k: r.get(k) for k in ("method", "label", "status", "headline")}
            for r in w["overview"] if isinstance(r, dict)]
    return {"run": url, "date": day, "stale": age is None or age > STALE_DAYS, "rows": rows}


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
            "sections": sections, "debt": build_debt(_stale_counts(rows, qa), dt.datetime.now(dt.timezone.utc).date()),
            "compare": {"main_run": None, "main_date": None, "reason": None}, "withheld": 0,
            "findings": build_findings(qa=qa)}
    if workflow == "qa":
        data["weekly"] = _weekly(qa, dt.datetime.now(dt.timezone.utc).date())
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
    return "Debt" if m == "debt" else summary.LABELS.get(m, m)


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


FOOTER = "Public-safe report: counts, paths, lines and names only. Security scan detail: security-report.html in the security-scan artifact."


def _age(v):
    return "unknown" if v is None else v


def debt_tables(debt):
    """The debt section as three tables (contracts/report-layout.md §5)."""
    t = [table("Deferred targets", ("Method", "Target", "Reason", "Age (days)"),
               [[e.get("method"), e["key"], e["reason"], _age(e["age_days"])] for e in debt["targets"]]),
         table("Baselines", ("File", "Entries", "Stale in this run", "Oldest (days)"),
               [[f["source"], f["entries"], f["stale"], _age(f["oldest_days"])] for f in debt["files"]]),
         table("Review overdue", ("File", "Entry", "Review by"),
               [[e["source"], e["key"], e["review_by"]] for e in debt["overdue"]])]
    return {"method": "debt", "available": True, "tables": t}


def _md_weekly(data):
    if "weekly" not in data:
        return []
    w = data["weekly"]
    if not w:
        return ["## Latest weekly run", "", "No weekly report available.", ""]
    rows = [[r["label"], _status(r["status"]), r["headline"], w["date"]] for r in w["rows"]]
    return ([f"## Latest weekly run{' (stale)' if w['stale'] else ''}", "", f"From run {w['run']}.", ""]
            + _md_table(("Check", "Status", "Result", "Run"), rows) + [""])


def verdict(data):
    """One plain sentence on this run, then the known problems count."""
    bad = [r["label"] for r in data["overview"] if r["status"] == "fail"]
    f = data.get("findings") or {"rows": []}
    n = {k: sum(1 for r in f["rows"] if r[0] == k) for k in PRIORITY}
    bugs = sum(1 for r in f["rows"] if r[1] == "product bug")
    first = (f"This run: {len(bad)} check(s) failed ({', '.join(bad)}). Fix these before merging."
             if bad else "This run: no new problems found. All checks passed or only show known problems.")
    known = (f"Known problems: {len(f['rows'])} ({n['high']} high, {n['medium']} medium, {n['low']} low); "
             f"{bugs} are product bugs. What to fix is listed below, most urgent first.")
    return [first, "", known]


def _md_findings(data):
    f = data.get("findings")
    if not f:
        return []
    out = ["## Summary", ""] + verdict(data) + ["", "## What needs fixing", ""]
    if not f["rows"]:
        return out + ["No known problems.", ""]
    rows = [[r[5] or "", r[0], r[1], r[6] or r[2], r[3]] for r in f["rows"]]
    return out + _md_table(("ID", "Priority", "Kind", "Problem", "Fix"), rows) + [""]


# ---------------------------------------------------------------- findings report (FR-021)

WHAT = {"cov-py": "Share of backend code that the tests run", "cov-web": "Share of web UI code that the tests run",
        "prop": "Random inputs checked against stated rules", "fuzz": "Long random-input runs",
        "mut": "Do tests notice small deliberate code changes?", "formal": "Lock, lease and session logic proved with TLA+",
        "formal-deep": "Same models, larger state space", "dast": "Attacks and API checks against the running app",
        "sql": "SQL queries built safely", "sql-owners": "Which module writes which database table",
        "config": "Settings read only through config.py", "deps": "Known vulnerabilities in QA tool packages",
        "sast": "Security bugs in the source code (Bandit, project rules)",
        "sca": "Known vulnerabilities in the packages the product ships",
        "gate": "All release checks together"}
VERDICT = {"pass": "OK", "warn": "Known issues, nothing new", "fail": "ACTION NEEDED", "skip": "Not run"}
SEV = {"high": "High", "medium": "Medium", "low": "Low"}


def findings_doc(data):
    """The readable findings report as a list of blocks: (kind, payload). Rendered to md and html."""
    f = data.get("findings") or {"rows": []}
    rows = f["rows"]
    fix = [r for r in rows if r[1] == "product bug"]
    gaps = [r for r in rows if r[1] == "test gap"]
    debt = [r for r in rows if r[1] == "design debt"]
    b = [("h1", "Quality and security findings"),
         ("p", " · ".join(_head(data))),
         ("h2", "1. Summary")]
    b += [("p", line) for line in verdict(data) if line]
    count = lambda pr: sum(1 for x in fix if x[0] == pr)  # noqa: E731
    b.append(("table", (("Group", "Count"),
                        [["Product findings, high", count("high")], ["Product findings, medium", count("medium")],
                         ["Product findings, low", count("low")], ["Test gaps", len(gaps)], ["Design debt", len(debt)]])))
    b += [("h2", "2. What was tested"),
          ("table", (("Test category", "What it checks", "Result", "Verdict"),
                     [[o["label"], WHAT.get(o["method"], ""), o["headline"], VERDICT.get(o["status"], o["status"])]
                      for o in data["overview"]]))]
    b.append(("h2", "3. Findings to fix"))
    if not fix:
        b.append(("p", "No product findings."))
    # generated low-priority rows (spec 003: C-nn, S-nn) go in one table, so the blocks stay readable
    minor = [x for x in fix if x[0] == "low" and (x[5] or "")[:1] in ("C", "S")]
    for x in fix:
        if x in minor:
            continue
        b.append(("h3", f"{x[5] or '?'} · {SEV.get(x[0], x[0])} · {x[6] or x[2]}"))
        b.append(("list", [("What", x[2]), ("Where", x[7] or "not recorded"), ("Impact", x[8] or "not recorded"),
                           ("Fix", x[3]), ("Found by", x[4] or "")]))
    if minor:
        b.append(("h3", f"Low priority ({len(minor)})"))
        b.append(("table", (("ID", "Item", "Where", "Fix"), [[x[5], x[2], x[7] or "", x[3]] for x in minor])))
    for title, group in (("4. Test gaps", gaps), ("5. Design debt", debt)):
        b.append(("h2", title))
        b.append(("table", (("ID", "Item", "Where", "Fix"),
                            [[x[5] or "", x[6] or x[2], x[7] or "", x[3]] for x in group])) if group
                 else ("p", "None."))
    b += [("h2", "6. Sources"),
          ("p", "Known problems: tests/fixtures/quality/deferred-targets.json (reviewed). "
                "C-nn rows: the source code security scan (counts per rule and file; lines: task qa:sast). "
                "S-nn rows: the dependency scan (sca-report.html in the sca-report artifact). "
                "Figures: the method results of this run. Full tables: report.html in the same folder."),
          ("p", f"{FOOTER} {VERSION}.")]
    return b


def render_findings_md(data):
    out = []
    for kind, v in findings_doc(data):
        if kind in ("h1", "h2", "h3"):
            out += ["#" * int(kind[1]) + " " + v, ""]
        elif kind == "p":
            out += [v, ""]
        elif kind == "list":
            out += [f"- **{k}:** {t}" for k, t in v] + [""]
        else:
            out += _md_table(*v) + [""]
    return "\n".join(out)


def render_findings_html(data):
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           f"<title>Quality and security findings</title><style>{CSS}</style></head><body>"]
    for kind, v in findings_doc(data):
        if kind in ("h1", "h2", "h3"):
            out.append(f"<{kind}>{html.escape(v)}</{kind}>")
        elif kind == "p":
            out.append(f"<p>{html.escape(v)}</p>")
        elif kind == "list":
            out.append("<ul>" + "".join(f"<li><strong>{html.escape(k)}:</strong> {html.escape(str(t))}</li>"
                                        for k, t in v) + "</ul>")
        else:
            cols, rows = v
            out.append(_html_table(cols[0], cols, [[_h(c) for c in row] for row in rows]))
    out += ["</body></html>", ""]
    return "\n".join(out)


GLOSSARY = ["## Words used in this report", "",
            "- **pass / warn / fail**: fail blocks the change; warn means known problems or reduced checks, nothing new.",
            "- **baseline**: problems already accepted and listed in a reviewed file; only new ones fail the check.",
            "- **deferred target**: a known problem with a reason, waiting for a fix.",
            "- **coverage**: the share of code lines that the tests run.",
            "- **mutation score**: the share of small deliberate code changes that the tests detect.",
            "- **foreign write**: a module writes to a database table that another module owns.", ""]


def render_md(data):
    title, sub = _head(data)
    out = [f"# {title}", sub, ""] + _md_findings(data) + ["## Checks in this run", ""] + _md_overview(data) + [""] + _md_weekly(data)
    for s in data["sections"]:
        out += _md_section(s)
    out += _md_section(debt_tables(data["debt"]))
    out += GLOSSARY + ["---", f"{FOOTER} {VERSION}.", ""]
    return "\n".join(out)


def render_comment(data):
    title, sub = _head(data)
    r = data["run"]
    last = f"Full report: artifact `qa-report` of run {r['url'] or 'local'}."
    head = (["<!-- qa-report -->", f"# {title}", sub, ""] + _md_findings(data)
            + ["## Checks in this run", ""] + _md_overview(data) + [""] + _md_weekly(data))
    secs = []
    for s in data["sections"]:
        inner = _md_section(s)[2:]
        secs += [f"<details><summary>{_label(s['method'])}</summary>", ""] + inner + ["</details>", ""]
    d = data["debt"]
    counts = (f"Debt: {len(d['targets'])} deferred targets · {sum(f['entries'] for f in d['files'])} baseline "
              f"entries in {len(d['files'])} files · {len(d['overdue'])} reviews overdue.")
    full = "\n".join(head + secs + [counts, "", last, ""])
    if len(full.encode("utf-8")) <= COMMENT_MAX:
        return full
    # cut whole blocks only: keep header and overview, then the last line
    return "\n".join(head + ["Method detail is too long for a comment.", "", counts, "", last, ""])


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
           f"<h1>{html.escape(title)}</h1>", f'<p class="sub">{html.escape(sub)}</p>']
    f = data.get("findings")
    if f:
        out.append("<h2 id=\"summary\">Summary</h2>")
        out += [f"<p>{html.escape(line)}</p>" for line in verdict(data) if line]
        out.append("<h2 id=\"fix\">What needs fixing</h2>")
        out.append(_html_table("Known problems, most urgent first", f["columns"],
                               [[_h(c) for c in r] for r in f["rows"]]) if f["rows"] else "<p>No known problems.</p>")
    out.append("<h2>Checks in this run</h2>")
    rows = [[f'<a href="#{html.escape(r["method"])}">{html.escape(r["label"])}</a>', html.escape(_status(r["status"])),
             html.escape(r["headline"]), html.escape(_signed(r.get("delta_baseline"))),
             html.escape(_signed(r.get("delta_main")))] for r in data["overview"]]
    out.append(_html_table("One row per method result", ("Check", "Status", "Result", "vs baseline", "vs main"), rows))
    if "weekly" in data:
        w = data["weekly"]
        out.append(f"<h2 id=\"weekly\">Latest weekly run{' (stale)' if w and w['stale'] else ''}</h2>")
        if not w:
            out.append("<p>No weekly report available.</p>")
        else:
            link = f'<a href="{html.escape(w["run"])}">{html.escape(w["date"])}</a>'
            out.append(_html_table("Status per weekly method", ("Check", "Status", "Result", "Run"),
                                   [[html.escape(r["label"]), html.escape(_status(r["status"])),
                                     html.escape(r["headline"]), link] for r in w["rows"]]))
    for s in data["sections"] + [debt_tables(data["debt"])]:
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
    out.append("<h2 id=\"words\">Words used in this report</h2><ul>")
    out += [f"<li>{html.escape(g[2:]).replace('**', '')}</li>" for g in GLOSSARY[2:-1]]
    out += ["</ul>", f"<hr><p>{html.escape(FOOTER)} {VERSION}.</p>", "</body></html>", ""]
    return "\n".join(out)


def write(data, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    files = {"report.json": json.dumps(data, indent=1, ensure_ascii=False) + "\n", "report.md": render_md(data),
             "report.html": render_html(data), "comment.md": render_comment(data),
             "findings.md": render_findings_md(data), "findings.html": render_findings_html(data)}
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
    mut = _load_json(qa / "mut" / "report.json")
    if isinstance(mut, dict) and tab("mut", "Modules"):
        same(tab("mut", "Modules")["total"], len(mut))
        same(tab("mut", "Surviving mutants")["total"],
             sum(len(m.get("survivors") or []) for m in mut.values() if isinstance(m, dict)))
    deps = _load_json(qa / "deps" / "report.json")
    if isinstance(deps, dict) and tab("deps", "Vulnerable packages"):
        same(tab("deps", "Vulnerable packages")["total"], len(deps.get("findings") or []))
        same((rows.get("deps", {}).get("metrics") or {}).get("total"), len(deps.get("findings") or []))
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


def _self_test_debt() -> int:
    """T025: ages and overdue flags from a throwaway git repository with known dates."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        f = repo / FIX / "deferred-targets.json"
        p = repo / FIX / "prop-findings.json"
        f.parent.mkdir(parents=True)

        def commit(day, targets, props):
            f.write_text(json.dumps(targets, indent=1), encoding="utf-8")
            p.write_text(json.dumps(props, indent=1), encoding="utf-8")
            env = dict(os.environ, GIT_AUTHOR_DATE=f"{day}T12:00:00Z", GIT_COMMITTER_DATE=f"{day}T12:00:00Z",
                       GIT_AUTHOR_NAME="qa", GIT_AUTHOR_EMAIL="qa@invalid", GIT_COMMITTER_NAME="qa",
                       GIT_COMMITTER_EMAIL="qa@invalid")
            for args in (["add", "-A"], ["commit", "-q", "--no-gpg-sign", "-m", day]):
                subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, check=True)

        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, capture_output=True, check=True)
        a = {"method": "sql", "target": "old target", "reason": "first"}
        b = {"method": "dast", "target": "new target", "reason": "second"}
        late = {"suite": "s_prop", "property": "p", "reason": "r", "deferred": "x", "review_by": "2026-02-01"}
        commit("2026-01-01", [a], [])
        commit("2026-03-01", [a, b], [late])
        today = dt.date(2026, 3, 11)
        debt = build_debt({}, today, repo=repo, ref="HEAD",
                          read=lambda n: (repo / FIX / n).read_text(encoding="utf-8"))
        ages = {e["key"]: e["age_days"] for e in debt["targets"]}
        files = {x["source"]: x for x in debt["files"]}
        bad = (ages != {"old target": 69, "new target": 10}
               or [e["key"] for e in debt["targets"]] != ["old target", "new target"]
               or [e["key"] for e in debt["overdue"]] != ["s_prop.p"]
               or files["deferred-targets.json"]["oldest_days"] != 69
               or files["prop-findings.json"]["entries"] != 1)
        if bad:
            log("self-test: debt ages or overdue flags differ")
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
        w = data.get("weekly") or {}
        if expected.get("weekly") != {"rows": len(w.get("rows", [])), "stale": w.get("stale")}:
            diffs += 1
            log("self-test: weekly block differs")
        md = (out / "report.md").read_text(encoding="utf-8")
        page = (out / "report.html").read_text(encoding="utf-8")
        comment = (out / "comment.md").read_text(encoding="utf-8")
        for what, bad in (("html script", "<script" in page), ("html link", "<link" in page),
                          ("html image", "<img" in page), ("html lang", 'lang="en"' not in page),
                          ("html caption", "<caption>" not in page),
                          ("comment marker", not comment.startswith("<!-- qa-report -->\n")),
                          ("comment size", len(comment.encode("utf-8")) > COMMENT_MAX),
                          ("cut row", "and 5 more (full list in artifact `coverage-backend`)" not in md),
                          ("weekly sections copied", "must not be copied" in md + page + comment),
                          ("weekly block", "## Latest weekly run (stale)" not in md)):
            if bad:
                diffs += 1
                log(f"self-test: {what} check failed")
        diffs += cross_check(qa, out)
        diffs += _self_test_compare(qa, out)
        diffs += _self_test_debt()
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
