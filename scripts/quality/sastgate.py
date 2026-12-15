#!/usr/bin/env python3
"""SAST gate (spec 003, T006, T009, T012, FR-001 to FR-007, FR-014, FR-016, research R1 to R4).

Runs Bandit (Python) and the project Semgrep rules (scripts/quality/semgrep/security.yml) on
gateway/app, agent and frontend/src, offline. Maps every finding to a gate severity (R2), keys it
(`tool:rule:file:sha12:occurrence`, R4), matches it against the reviewed baseline read from the
base branch (basefile.py, SC-006) and writes:

- result `sast` (fail: new high/medium · warn: new low, stale or overdue entries · pass);
- `.qa/sast/report.json` (contracts/sast-report.schema.json): counts per rule and file only;
- `.qa/sast/findings.json` (file, line, snippet): local runs only, never when GITHUB_ACTIONS=true
  (FR-016). sast_html.py renders it.

The product is tested, never changed: findings go to the baseline and the reports.

usage: sastgate.py --scan [--root DIR] [--seconds N]
       sastgate.py --write-baseline [--root DIR]   (first baseline, FR-006a)
       sastgate.py --self-test
Exit: 0 pass/warn · 1 fail · 2 tool missing, scan error or malformed baseline/config.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import basefile  # noqa: E402
import result  # noqa: E402

BASELINE = "tests/fixtures/quality/sast-baseline.json"
CONFIG = "tests/fixtures/quality/sast-config.json"
RULES = HERE / "semgrep" / "security.yml"
PLANTS = ROOT / "tests" / "fixtures" / "quality" / "sast-plants"
BANDIT_TARGETS = ("gateway/app", "agent/ptyd.py")
SEMGREP_TARGETS = ("gateway/app", "agent", "frontend/src")
SCOPE = re.compile(r"^(gateway/app|agent|frontend/src)/[A-Za-z0-9_./-]{1,200}$")
CLASSES = ("injection", "path", "deserialisation", "crypto", "secret", "subprocess", "xss", "other")
SEVERITIES = ("high", "medium", "low")
SEV_RANK = {"high": 0, "medium": 1, "low": 2}
FIRST_REASON = "pre-existing, not yet triaged"
REVIEW_DAYS = 90
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


class Bad(Exception):
    """Malformed config or baseline, or a scanner that could not run (exit 2)."""


# ---------- helpers ----------

def glob_re(glob: str) -> re.Pattern:
    """`*` and `?` never cross `/`; `**/` matches zero or more folders; a trailing `**` anything."""
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def bandit_severity(sev: str, conf: str) -> str:
    """Research R2: Bandit severity × confidence → gate severity."""
    sev, conf = sev.upper(), conf.upper()
    if sev == "HIGH":
        return "high" if conf in ("HIGH", "MEDIUM") else "medium"
    if sev == "MEDIUM":
        return "medium" if conf in ("HIGH", "MEDIUM") else "low"
    return "low"


def line_sha(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:12]


def today() -> dt.date:
    v = os.environ.get("QA_TODAY", "")
    return dt.date.fromisoformat(v) if v else dt.date.today()


def load_doc(rel: str, default):
    """A reviewed fixture from the base branch (basefile.py, SC-006)."""
    try:
        return json.loads(basefile.read(rel, allow_missing=True))
    except basefile.BaseFileError as e:
        if "does not exist" in str(e):
            return default
        raise Bad(f"{rel}: {e}") from None
    except ValueError as e:
        raise Bad(f"{rel}: not JSON ({e})") from None


def check_config(cfg) -> dict:
    if not isinstance(cfg, dict):
        raise Bad("sast-config.json: must be an object")
    for name in ("exclude_tests", "exclude_paths"):
        for i, e in enumerate(cfg.get(name, [])):
            key = "id" if name == "exclude_tests" else "glob"
            if not isinstance(e, dict) or not e.get(key) or len(str(e.get("reason", ""))) < 10:
                raise Bad(f"sast-config.json: {name}[{i}]: needs {key} and a reason")
    for k, v in cfg.get("class", {}).items():
        if v not in CLASSES:
            raise Bad(f"sast-config.json: class of {k}: {v!r} is not one of {', '.join(CLASSES)}")
    return cfg


def check_baseline(entries) -> list:
    if not isinstance(entries, list):
        raise Bad("sast-baseline.json: must be an array")
    seen = set()
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            raise Bad(f"sast-baseline.json: entry {i}: not an object")
        for f in ("key", "rule", "file", "reason", "reviewer", "added", "review_by"):
            if not e.get(f):
                raise Bad(f"sast-baseline.json: entry {i}: {f} missing")
        if e["key"] in seen:
            raise Bad(f"sast-baseline.json: entry {i}: duplicate key")
        seen.add(e["key"])
        if len(str(e["reason"])) < 20:
            raise Bad(f"sast-baseline.json: entry {i}: reason shorter than 20 characters")
        if not _LOGIN.match(str(e["reviewer"])):
            raise Bad(f"sast-baseline.json: entry {i}: reviewer is not a GitHub login")
        for f in ("added", "review_by"):
            if not _DATE.match(str(e[f])):
                raise Bad(f"sast-baseline.json: entry {i}: {f} is not YYYY-MM-DD")
    return entries


# ---------- scanners ----------

def _tool(name: str) -> str:
    """The scanner next to this interpreter (QA venv) first, then PATH."""
    cand = Path(sys.executable).parent / name
    if cand.exists():
        return str(cand)
    found = shutil.which(name)
    if not found:
        raise Bad(f"{name} is missing (pip install --require-hashes -r scripts/quality/requirements.txt)")
    return found


def run_bandit(root: Path, cfg: dict, raw: Path) -> dict:
    targets = [t for t in BANDIT_TARGETS if (root / t).exists()]
    if not targets:
        return {"results": [], "errors": []}
    skip = ",".join(e["id"] for e in cfg.get("exclude_tests", []))
    out = raw / "bandit.json"
    cmd = [_tool("bandit"), "-q", "-r", *targets, "-f", "json", "-o", str(out)]
    if skip:
        cmd += ["--skip", skip]
    p = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    if p.returncode not in (0, 1) or not out.exists():
        raise Bad(f"bandit failed (exit {p.returncode})")
    return json.loads(out.read_text(encoding="utf-8"))


def run_semgrep(root: Path, cfg: dict, raw: Path) -> dict:
    targets = [t for t in SEMGREP_TARGETS if (root / t).exists()]
    if not targets:
        return {"results": [], "errors": []}
    cmd = [_tool("semgrep"), "scan", "--metrics=off", "--disable-version-check", "--quiet",
           "--config", str(RULES), "--json"]
    for e in cfg.get("exclude_paths", []):
        last = e["glob"].rstrip("/*").rsplit("/", 1)[-1]  # basename part; the gate filters the rest
        if last:
            cmd += ["--exclude", last]
    out = raw / "semgrep.json"
    with out.open("w", encoding="utf-8") as fh:
        p = subprocess.run(cmd + targets, cwd=root, stdout=fh, stderr=subprocess.PIPE, text=True)
    if p.returncode not in (0, 1):
        raise Bad(f"semgrep failed (exit {p.returncode})")
    return json.loads(out.read_text(encoding="utf-8"))


def _rule_meta() -> dict:
    """Semgrep rule metadata, read with the small subset of YAML the rule file uses."""
    meta, cur, in_meta = {}, None, False
    for line in RULES.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^  - id: (\S+)", line)
        if m:
            cur, in_meta = m.group(1), False
            meta[cur] = {}
            continue
        if cur is None:
            continue
        if re.match(r"^    metadata:\s*$", line):
            in_meta = True
            continue
        if in_meta:
            m = re.match(r"^      (\w+): (.+)$", line)
            if m:
                meta[cur][m.group(1)] = m.group(2).strip()
            elif re.match(r"^    \S", line):
                in_meta = False
        m = re.match(r"^    message: (.+)$", line)
        if m:
            meta[cur]["message"] = m.group(1).strip()
    return meta


# ---------- findings ----------

def collect(bandit: dict, semgrep: dict, root: Path, cfg: dict) -> tuple[list, int]:
    """Findings in scope, keyed (R4). Returns (findings, scanner_errors)."""
    excl_tests = {e["id"] for e in cfg.get("exclude_tests", [])}
    excl_paths = [glob_re(e["glob"]) for e in cfg.get("exclude_paths", [])]
    meta = _rule_meta()
    cache: dict[str, list[str]] = {}

    def src_line(path: str, n: int) -> str:
        if path not in cache:
            try:
                cache[path] = (root / path).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                cache[path] = []
        lines = cache[path]
        return lines[n - 1] if 0 < n <= len(lines) else ""

    def rel(p: str) -> str:
        full = Path(p) if os.path.isabs(p) else root / p
        return os.path.relpath(full, root).replace(os.sep, "/")

    raw = []
    for r in bandit.get("results", []):
        rule = r["test_id"]
        if rule in excl_tests:
            continue
        raw.append({"tool": "bandit", "rule": rule, "file": rel(r["filename"]), "line": r["line_number"],
                    "class": cfg.get("class", {}).get(rule, "other"),
                    "severity": bandit_severity(r["issue_severity"], r["issue_confidence"]),
                    "explanation": r.get("issue_text", ""),
                    "fix": cfg.get("fix", {}).get(rule, "See the Bandit documentation for " + rule + ".")})
    for r in semgrep.get("results", []):
        rule = r["check_id"].rsplit(".", 1)[-1]
        m = meta.get(rule, {})
        path = rel(r["path"])
        if m.get("only_under") and not path.startswith(m["only_under"]):
            continue
        sev = m.get("severity", "medium")
        raw.append({"tool": "semgrep", "rule": rule, "file": path, "line": r["start"]["line"],
                    "class": m.get("class", "other") if m.get("class") in CLASSES else "other",
                    "severity": sev if sev in SEVERITIES else "medium",
                    "explanation": m.get("message", r.get("extra", {}).get("message", "")),
                    "fix": m.get("fix", "")})
    out, occ = [], {}
    for f in sorted(raw, key=lambda x: (x["file"], x["line"], x["tool"], x["rule"])):
        if not SCOPE.match(f["file"]) or any(g.match(f["file"]) for g in excl_paths):
            continue
        f["snippet"] = src_line(f["file"], f["line"]).strip()[:200]
        sha = line_sha(src_line(f["file"], f["line"]))
        base = f"{f['tool']}:{f['rule']}:{f['file']}:{sha}"
        n = occ.get(base, 0)
        occ[base] = n + 1
        f["key"] = f"{base}:{n}"
        out.append(f)
    errors = len(bandit.get("errors", [])) + len(semgrep.get("errors", []))
    return out, errors


def classify(findings: list, entries: list, on: dt.date):
    """Mark each finding new or baselined. Returns (stale entries, overdue entries)."""
    by_key = {e["key"]: e for e in entries}
    used = set()
    for f in findings:
        e = by_key.get(f["key"])
        f["baselined"] = e is not None
        if e:
            used.add(f["key"])
    stale = [e for e in entries if e["key"] not in used]
    overdue = [e for e in entries if e["key"] in used and str(e["review_by"]) < on.isoformat()]
    return stale, overdue


def summarise(findings, stale, overdue) -> dict:
    new = [f for f in findings if not f["baselined"]]
    m = {"new_high": sum(f["severity"] == "high" for f in new),
         "new_medium": sum(f["severity"] == "medium" for f in new),
         "new_low": sum(f["severity"] == "low" for f in new),
         "baselined": sum(f["baselined"] for f in findings),
         "stale": len(stale), "overdue": len(overdue),
         "files": len({f["file"] for f in findings}),
         "rules": len({(f["tool"], f["rule"]) for f in findings})}
    if m["new_high"] or m["new_medium"]:
        status = "fail"
    elif m["new_low"] or stale or overdue:
        status = "warn"
    else:
        status = "pass"
    return {"status": status, "metrics": m}


def report_doc(findings, stale, overdue) -> dict:
    """contracts/sast-report.schema.json: no line, no snippet (FR-016)."""
    groups = {}
    for f in findings:
        k = (f["tool"], f["rule"], f["class"], f["severity"], f["file"])
        g = groups.setdefault(k, {"tool": f["tool"], "rule": f["rule"], "class": f["class"],
                                  "severity": f["severity"], "file": f["file"], "new": 0, "baselined": 0})
        g["baselined" if f["baselined"] else "new"] += 1
    rows = sorted(groups.values(), key=lambda g: (g["new"] == 0, SEV_RANK[g["severity"]], g["rule"], g["file"]))
    return {"groups": rows[:500],
            "new": sum(not f["baselined"] for f in findings),
            "baselined": sum(f["baselined"] for f in findings),
            "stale": len(stale), "overdue": len(overdue)}


def headline(s: dict) -> str:
    m = s["metrics"]
    new = m["new_high"] + m["new_medium"] + m["new_low"]
    parts = [f"{new} new ({m['new_high']} high, {m['new_medium']} medium)" if new else "0 new",
             f"{m['baselined']} known"]
    if m["stale"]:
        parts.append(f"{m['stale']} stale")
    if m["overdue"]:
        parts.append(f"{m['overdue']} overdue")
    return " · ".join(parts)[:60]


def scan(root: Path, cfg: dict):
    """Run both scanners in a private temp folder; raw outputs hold lines, so they never stay."""
    raw = Path(tempfile.mkdtemp(prefix="qa-sast-raw-"))
    try:
        b = run_bandit(root, cfg, raw)
        s = run_semgrep(root, cfg, raw)
    finally:
        shutil.rmtree(raw, ignore_errors=True)
    return collect(b, s, root, cfg)


# ---------- modes ----------

def gate(root: Path, seconds=None, out_dir=None, qa_dir=None, quiet=False) -> int:
    t0 = time.monotonic()
    ci = os.environ.get("GITHUB_ACTIONS") == "true"
    cfg = check_config(load_doc(CONFIG, {}))
    entries = check_baseline(load_doc(BASELINE, []))
    findings, errors = scan(root, cfg)
    stale, overdue = classify(findings, entries, today())
    s = summarise(findings, stale, overdue)
    if errors and s["status"] == "pass":
        s["status"] = "warn"
    s["metrics"]["scan_errors"] = errors
    out = Path(out_dir) if out_dir else Path(qa_dir or result.QA_DIR) / "sast"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report_doc(findings, stale, overdue), indent=2) + "\n",
                                     encoding="utf-8")
    if not ci:
        full = sorted(findings, key=lambda f: (f["baselined"], SEV_RANK[f["severity"]], f["file"], f["line"]))
        (out / "findings.json").write_text(json.dumps({
            "findings": full,
            "stale": [{k: e[k] for k in ("key", "rule", "file", "review_by")} for e in stale],
            "overdue": [{k: e[k] for k in ("key", "rule", "file", "review_by")} for e in overdue],
            "metrics": s["metrics"], "status": s["status"]}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")
    secs = seconds if seconds is not None else round(time.monotonic() - t0)
    result.write_result("sast", s["status"], headline(s), s["metrics"], artifact="sast",
                        seconds=secs, out_dir=qa_dir)
    if not quiet:
        _print(findings, stale, overdue, s, errors, ci)
    return 1 if s["status"] == "fail" else 0


def _print(findings, stale, overdue, s, errors, ci):
    m = s["metrics"]
    new = [f for f in findings if not f["baselined"]]
    print(f"sast: {s['status']} · new high {m['new_high']} · new medium {m['new_medium']} · "
          f"new low {m['new_low']} · known {m['baselined']} · stale {m['stale']} · overdue {m['overdue']}")
    if errors:
        print(f"sast: {errors} file(s) could not be parsed by a scanner")
    if ci:
        # FR-016: counts per rule and file only; no line number, no code.
        groups = {}
        for f in new:
            groups[(f["severity"], f["rule"], f["file"])] = groups.get((f["severity"], f["rule"], f["file"]), 0) + 1
        for (sev, rule, file), n in sorted(groups.items(), key=lambda x: (SEV_RANK[x[0][0]], x[0][1], x[0][2])):
            print(f"sast: new {sev} {rule} in {file} ×{n}")
        if new:
            print("sast: run `task qa:sast` locally for lines and fixes (.qa/sast/sast-report.html)")
    else:
        for f in sorted(new, key=lambda f: (SEV_RANK[f["severity"]], f["file"], f["line"])):
            print(f"sast: NEW {f['severity']} {f['rule']} {f['file']}:{f['line']}  {f['explanation'][:100]}")
    for e in stale:
        print(f"sast: stale baseline entry {e['rule']} in {e['file']} (no longer found; remove it)")
    for e in overdue:
        print(f"sast: overdue review {e['rule']} in {e['file']} (review_by {e['review_by']})")


def write_baseline(root: Path) -> int:
    """FR-006a: every current finding, reason 'pre-existing, not yet triaged', review in 90 days."""
    cfg = check_config(json.loads((ROOT / CONFIG).read_text(encoding="utf-8")))
    findings, _ = scan(root, cfg)
    on = today()
    reviewer = os.environ.get("QA_REVIEWER", "mariusgologan")
    entries = [{"key": f["key"], "rule": f["rule"], "file": f["file"], "severity": f["severity"],
                "reason": FIRST_REASON, "reviewer": reviewer, "added": on.isoformat(),
                "review_by": (on + dt.timedelta(days=REVIEW_DAYS)).isoformat()} for f in findings]
    check_baseline(entries)
    (ROOT / BASELINE).write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")
    print(f"sastgate: wrote {len(entries)} entries to {BASELINE}")
    return 0


def self_test() -> int:
    bad = []
    # 1. R2 mapping, all nine cells.
    want = {("HIGH", "HIGH"): "high", ("HIGH", "MEDIUM"): "high", ("HIGH", "LOW"): "medium",
            ("MEDIUM", "HIGH"): "medium", ("MEDIUM", "MEDIUM"): "medium", ("MEDIUM", "LOW"): "low",
            ("LOW", "HIGH"): "low", ("LOW", "MEDIUM"): "low", ("LOW", "LOW"): "low"}
    for (s, c), exp in want.items():
        if bandit_severity(s, c) != exp:
            bad.append(f"severity {s}/{c} → {bandit_severity(s, c)}, expected {exp}")
    # glob: `**/` matches zero folders
    if not glob_re("frontend/src/**/*.test.ts").match("frontend/src/a.test.ts"):
        bad.append("glob frontend/src/**/*.test.ts misses frontend/src/a.test.ts")

    # 2. Plants (SC-001). Semgrep skips folders named tests, so scan a temp copy.
    exp = json.loads((PLANTS / "expected.json").read_text(encoding="utf-8"))
    cfg = check_config(json.loads((ROOT / CONFIG).read_text(encoding="utf-8")))
    tmp = Path(tempfile.mkdtemp(prefix="qa-sast-selftest-"))
    try:
        root = tmp / "root"
        shutil.copytree(PLANTS, root, ignore=shutil.ignore_patterns("expected.json", "README.md"))
        # stored as *.plant so code scanners (CodeQL) skip test code that is vulnerable on purpose
        for f in list(root.rglob("*.plant")):
            f.rename(f.with_suffix(""))
        findings, errors = scan(root, cfg)
        if errors:
            bad.append(f"{errors} scanner parse error(s) on the plants")
        got = {(f["rule"], f["file"], f["line"]) for f in findings}
        for p in exp["positives"]:
            if (p["rule"], p["file"], p["line"]) not in got:
                bad.append(f"missed {p['rule']} at {p['file']}:{p['line']}")
        for n in exp["negatives"]:
            hits = [f for f in findings if f["file"] == n["file"] and f["rule"] in n["rules"]]
            if hits:
                bad.append(f"negative {n['file']} gave {', '.join(sorted({h['rule'] for h in hits}))}")
        for f in findings:
            if f["file"] in exp.get("excluded", []):
                bad.append(f"excluded file {f['file']} gave {f['rule']}")
        classes = {f["class"] for f in findings}
        for c in ("injection", "path", "deserialisation", "crypto", "secret", "subprocess", "xss"):
            if c not in classes:
                bad.append(f"no finding of class {c}")

        # 3. Baseline states on the plant findings.
        on = dt.date(2027, 1, 1)
        def entry(f, review_by="2027-03-01"):
            return {"key": f["key"], "rule": f["rule"], "file": f["file"], "reason": FIRST_REASON,
                    "reviewer": "mariusgologan", "added": "2026-12-15", "review_by": review_by}
        all_in = [entry(f) for f in findings]
        fs = [dict(f) for f in findings]
        stale, overdue = classify(fs, all_in, on)
        s = summarise(fs, stale, overdue)
        if s["status"] != "pass" or stale or overdue:
            bad.append(f"all-baselined plants gave {s['status']} (stale {len(stale)}, overdue {len(overdue)})")
        ghost = dict(all_in[0], key="bandit:B602:gateway/app/gone.py:000000000000:0", file="gateway/app/gone.py")
        fs = [dict(f) for f in findings]
        stale, overdue = classify(fs, all_in + [ghost], on)
        if summarise(fs, stale, overdue)["status"] != "warn" or len(stale) != 1:
            bad.append("a stale entry did not give warn (FR-007)")
        late = [entry(f, "2026-12-31") if i == 0 else entry(f) for i, f in enumerate(findings)]
        fs = [dict(f) for f in findings]
        stale, overdue = classify(fs, late, on)
        if summarise(fs, stale, overdue)["status"] != "warn" or len(overdue) != 1:
            bad.append("an overdue entry did not give warn (FR-006a)")
        high = next(f for f in findings if f["severity"] == "high")
        fs = [dict(f) for f in findings]
        stale, overdue = classify(fs, [e for e in all_in if e["key"] != high["key"]], on)
        if summarise(fs, stale, overdue)["status"] != "fail":
            bad.append("an unbaselined high finding did not fail (FR-004)")

        # 4. SC-006: the gate reads the baseline from the base branch, not the PR copy.
        real = basefile.read
        base_text = "[]"
        basefile.read = lambda rel, allow_missing=False: (
            base_text if rel == BASELINE else real(rel, allow_missing))
        try:
            entries = check_baseline(load_doc(BASELINE, None))
        finally:
            basefile.read = real
        if entries != []:
            bad.append("the baseline was not read through basefile.py (SC-006)")

        # 5. Report has no line number or snippet (FR-016).
        classify(findings, [], on)
        doc = json.dumps(report_doc(findings, [], []))
        for f in findings:
            if f["snippet"] and f["snippet"] in doc:
                bad.append(f"report.json holds a snippet of {f['file']}")
                break
        if '"line"' in doc or '"snippet"' in doc:
            bad.append("report.json has a line or snippet field")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for b in bad:
        print(f"sastgate: self-test: FAILED: {b}")
    print(f"sastgate: self-test: {'ok' if not bad else 'FAILED'} "
          f"({len(exp['positives'])} plants, {len(exp['negatives'])} negatives)")
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SAST gate (spec 003).")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--scan", action="store_true")
    g.add_argument("--write-baseline", action="store_true")
    g.add_argument("--self-test", action="store_true")
    ap.add_argument("--root", default=os.environ.get("QA_SAST_ROOT") or str(ROOT))
    ap.add_argument("--seconds", type=int)
    a = ap.parse_args(argv)
    try:
        if a.self_test:
            return self_test()
        root = Path(a.root).resolve()
        if a.write_baseline:
            return write_baseline(root)
        return gate(root, a.seconds)
    except Bad as e:
        print(f"sastgate: {e}", file=sys.stderr)
        return 2
    except result.ResultError as e:
        print(f"sastgate: result: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
