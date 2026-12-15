#!/usr/bin/env python3
"""Coverage gate (spec 001, User Story 1, FR-004 to FR-008, SC-002).

Reads the reports cov.sh wrote under .qa/cov/ and the baseline
tests/fixtures/quality/coverage-baseline.json (from the base branch on pull
requests, through basefile.py). Then:

- fails when gateway or frontend line or branch coverage drops more than the
  tolerance (0.5 points) below the baseline (FR-007);
- prints the top 10 files by drop and the 10 least-covered security-relevant
  modules (an `INV-NN` anchor, or a route permission through `authz.perm(`);
- labels files that only the `local`, `stack` and `root` groups import as
  "not measured in CI" (group names read from scripts/run-tests.sh, read-only);
- reports the agent figure, never gated (FR-004a), with `local_included`;
- writes the results `cov-py` and `cov-web` through result.py.

usage: covgate.py [--part py|web|all] [--tests-rc N] [--tests-log FILE] [--web-rc N]
                  [--local-included 0|1] [--allow-missing-baseline]
                  [--write-baseline FILE]
Exit: 0 pass · 1 gate or tests failed · 2 reports missing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import basefile  # noqa: E402
import result  # noqa: E402

COV = ROOT / ".qa" / "cov"
BASELINE = "tests/fixtures/quality/coverage-baseline.json"
TOP = 10


def _pct(n, d):
    return round(100.0 * n / d, 2) if d else 100.0


def py_figures(path: Path):
    """(line, branch, {file: line%}) from a coverage.py JSON report."""
    d = json.loads(path.read_text(encoding="utf-8"))
    t = d["totals"]
    files = {f: _pct(v["summary"]["covered_lines"], v["summary"]["num_statements"])
             for f, v in d["files"].items()}
    return (_pct(t["covered_lines"], t["num_statements"]),
            _pct(t.get("covered_branches", 0), t.get("num_branches", 0)), files)


def web_figures(path: Path):
    """(line, branch, {file: line%}) from a Vitest json-summary report."""
    d = json.loads(path.read_text(encoding="utf-8"))
    t = d.pop("total")
    files = {}
    for f, v in d.items():
        p = Path(f)
        try:
            p = p.resolve().relative_to(ROOT)
        except ValueError:
            pass
        files[p.as_posix()] = round(float(v["lines"]["pct"]), 2)
    return round(float(t["lines"]["pct"]), 2), round(float(t["branches"]["pct"]), 2), files


def security_modules():
    """Gateway modules with an INV-NN anchor or a route permission (authz.perm)."""
    out = set()
    for p in sorted((ROOT / "gateway" / "app").glob("*.py")):
        text = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r"\bINV-\d\d\b", text) or "authz.perm(" in text or p.name == "authz.py":
            out.add(p.relative_to(ROOT).as_posix())
    return out


def _group(text: str, name: str):
    m = re.search(rf'^{name}="([^"]*)"', text, re.M)
    return m.group(1).split() if m else []


def not_in_ci():
    """Gateway files imported only by tests of the local, stack and root groups."""
    text = (ROOT / "scripts" / "run-tests.sh").read_text(encoding="utf-8")
    ci = set(_group(text, "CI_TESTS") + _group(text, "CI_LAST"))
    other = set(_group(text, "LOCAL_TESTS") + _group(text, "STACK_TESTS") + _group(text, "ROOT_TESTS"))

    def mods(names):
        found = set()
        for n in names:
            p = ROOT / "tests" / f"{n}_test.py"
            if not p.is_file():
                continue
            t = p.read_text(encoding="utf-8", errors="replace")
            found.update(re.findall(r"\b(?:from|import)\s+app\.(\w+)", t))
            for grp in re.findall(r"from\s+app\s+import\s+\(?([\w\s,]+)\)?", t):
                found.update(x.strip() for x in grp.split(",") if x.strip())
        return {f"gateway/app/{m}.py" for m in found}

    return mods(other) - mods(ci)


def _bootstrap_pr() -> bool:
    """True only on the pull request that adds the QA tooling itself.

    FR-034: a gate reads its baseline from the base branch. The first PR can't:
    the base branch has neither the baseline nor this gate. Once covgate.py is on
    the base branch, this returns False and a missing baseline fails again.
    """
    base = os.environ.get("GITHUB_BASE_REF", "").strip()
    if not base or not re.match(r"^[A-Za-z0-9._/-]+$", base):
        return False
    import subprocess
    # actions/checkout fetches only the PR head: fetch the base tip first (as basefile.py does)
    if subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"origin/{base}"],
                      cwd=ROOT, capture_output=True).returncode != 0:
        subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin",
                        f"+refs/heads/{base}:refs/remotes/origin/{base}"], cwd=ROOT, capture_output=True)
    r = subprocess.run(["git", "cat-file", "-e", f"origin/{base}:scripts/quality/covgate.py"],
                       cwd=ROOT, capture_output=True)
    return r.returncode != 0 and subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"origin/{base}"],
        cwd=ROOT, capture_output=True).returncode == 0


INCOMPATIBLE = "tests/fixtures/quality/coverage-incompatible.json"


def failed_suites(log_path):
    """Suite names from run-tests.sh's RUN-TESTS-SUMMARY line, or None if absent."""
    try:
        text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = None
    for m in re.finditer(r"^RUN-TESTS-SUMMARY suite=\S+ ran=\d+ failed=(\d+):(.*)$", text, re.M):
        pass
    if not m:
        return None
    names = m.group(2).split()
    return names if len(names) == int(m.group(1)) else None


def incompatible_suites():
    """Suites known to fail only under coverage, read from the base branch (FR-034).

    This list relaxes the gate, so a PR can never add to it for its own run: off the
    first PR, a file missing on the base branch means an empty list, never the PR copy.
    """
    boot = _bootstrap_pr()
    try:
        items = json.loads(basefile.read(INCOMPATIBLE, allow_missing=boot))
    except basefile.BaseFileError as e:
        if e.code == 1:
            return set()
        raise
    ok = set()
    for it in items if isinstance(items, list) else []:
        if (isinstance(it, dict) and re.match(r"^[a-z0-9_]{1,64}$", str(it.get("suite", "")))
                and len(str(it.get("reason", ""))) >= 20 and it.get("reviewer")):
            ok.add(it["suite"])
    return ok


def _row(label, f, cur, base=None, tag=""):
    b = "" if base is None else f"  (baseline {base:.2f}, {cur - base:+.2f})"
    return f"  {cur:6.2f}%  {f}{b}{tag}"


def report_files(title, cur_files, base_files, sec=None, outside=frozenset()):
    lines = []
    drops = sorted(((base_files[f] - c, f) for f, c in cur_files.items()
                    if f in base_files and c < base_files[f] - 0.005), reverse=True)
    gone = sorted(f for f in base_files if f not in cur_files and f.startswith(title))
    if drops or gone:
        lines.append(f"cov: top {TOP} {title} files by drop:")
        for _, f in drops[:TOP]:
            tag = "  [not measured in CI]" if f in outside else ""
            lines.append(_row(title, f, cur_files[f], base_files[f], tag))
        for f in gone[:max(0, TOP - len(drops))]:
            lines.append(f"     gone  {f}")
    if sec is not None:
        least = sorted((c, f) for f, c in cur_files.items() if f in sec)[:TOP]
        lines.append(f"cov: {TOP} least-covered security-relevant modules (SC-002):")
        for c, f in least:
            tag = "  [not measured in CI]" if f in outside else ""
            lines.append(_row(title, f, c, tag=tag))
    return lines


def write_detail(path, areas, cur_files, base_files, sec=None, outside=frozenset()):
    """Write the coverage detail file the QA report reads (spec 002, data-model Detail files).

    Figures and repo paths only. Every drop is kept; the report cuts the list.
    """
    drops = sorted((round(c - base_files[f], 2), f) for f, c in cur_files.items()
                   if f in base_files and c < base_files[f] - 0.005)
    out = {"areas": areas,
           "drops": [{"file": f, "line": cur_files[f], "base_line": base_files[f], "delta": d,
                      "in_ci": f not in outside} for d, f in drops]}
    if sec is not None:
        out["least_covered_security"] = [{"file": f, "line": c, "in_ci": f not in outside}
                                         for c, f in sorted((c, f) for f, c in cur_files.items() if f in sec)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")


def _area(name, cur, base, gated):
    return {"area": name, "line": cur[0], "branch": cur[1], "base_line": base.get("line"),
            "base_branch": base.get("branch"), "gated": gated}


def gate(name, cur, base, tol):
    """Return (status, failures) for one area: cur and base are (line, branch)."""
    fails = []
    for kind, c, b in (("line", cur[0], base.get("line")), ("branch", cur[1], base.get("branch"))):
        if b is not None and c < b - tol:
            fails.append(f"{name} {kind} {c:.2f}% < baseline {b:.2f}% − {tol}")
    return ("fail" if fails else "pass"), fails


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Coverage gate.")
    ap.add_argument("--part", default="all", choices=("py", "web", "all"))
    ap.add_argument("--tests-rc", type=int, default=0)
    ap.add_argument("--web-rc", type=int, default=0)
    ap.add_argument("--tests-log", help="run-tests.sh output, for the coverage-incompatible list")
    ap.add_argument("--local-included", type=int, default=0, choices=(0, 1))
    ap.add_argument("--allow-missing-baseline", action="store_true")
    ap.add_argument("--write-baseline", metavar="FILE",
                    help="write a new baseline from this run (T018); never used by CI")
    a = ap.parse_args(argv)

    allow = a.allow_missing_baseline or _bootstrap_pr()
    try:
        baseline = json.loads(basefile.read(BASELINE, allow))
    except basefile.BaseFileError as e:
        if not allow and not a.write_baseline:
            print(f"cov: {e}", file=sys.stderr)
            return 2 if e.code == 2 else 1
        baseline = None
    tol = float((baseline or {}).get("tolerance", 0.5))
    base_files = (baseline or {}).get("files", {})
    worst = 0
    new = {"gateway": None, "frontend": None, "agent": None, "files": {}}

    if a.part in ("py", "all"):
        try:
            g_line, g_branch, g_files = py_figures(COV / "gateway.json")
            a_line, a_branch, _ = py_figures(COV / "agent.json")
        except (OSError, ValueError, KeyError):
            print("cov: gateway or agent report missing; run scripts/quality/cov.sh", file=sys.stderr)
            return 2
        new["gateway"] = {"line": g_line, "branch": g_branch}
        new["agent"] = {"line": a_line, "branch": a_branch}
        new["files"].update(g_files)
        base = (baseline or {}).get("gateway") or {}
        status, fails = gate("gateway", (g_line, g_branch), base, tol)
        known = []
        if a.tests_rc == 1 and a.tests_log:
            names = failed_suites(a.tests_log)
            allow_list = incompatible_suites()
            if names and set(names) <= allow_list:
                known = names
        if known:
            # failures that happen only under coverage: shown, not blocking
            print(f"cov: WARN: {len(known)} suite(s) fail only under coverage "
                  f"({INCOMPATIBLE}): {' '.join(known)}")
        elif a.tests_rc != 0:
            status = "fail"
            fails.append(f"scripts/run-tests.sh ci exited {a.tests_rc}")
        scope = "CI + local" if a.local_included else "CI only"
        print(f"cov: gateway {g_line:.2f}% line · {g_branch:.2f}% branch"
              + (f" (baseline {base['line']:.2f} · {base['branch']:.2f}, tolerance {tol})" if base else " (no baseline)"))
        print(f"cov: agent {a_line:.2f}% line · {a_branch:.2f}% branch (not gated, {scope})")
        sec, outside = security_modules(), not_in_ci()
        for line in report_files("gateway/", g_files, base_files, sec, outside):
            print(line)
        write_detail(COV / "report-py.json",
                     [_area("gateway", (g_line, g_branch), base, True),
                      _area("agent", (a_line, a_branch), (baseline or {}).get("agent") or {}, False)],
                     g_files, base_files, sec, outside)
        for f in fails:
            print(f"cov: FAIL: {f}")
        if (baseline is None or known) and status == "pass":
            status = "warn"
        metrics = {"line": g_line, "branch": g_branch, "agent_line": a_line,
                   "agent_branch": a_branch, "local_included": a.local_included,
                   "tests_rc": a.tests_rc, "cov_incompatible": len(known)}
        if base:
            metrics["delta"] = round(g_line - base["line"], 2)
        result.write_result("cov-py", status, f"{g_line:.2f}% line · {g_branch:.2f}% branch",
                            metrics, baseline=base.get("line"), artifact="coverage-backend")
        worst = max(worst, 1 if status == "fail" else 0)

    if a.part in ("web", "all"):
        try:
            w_line, w_branch, w_files = web_figures(COV / "web" / "coverage-summary.json")
        except (OSError, ValueError, KeyError):
            print("cov: frontend report missing; run scripts/quality/cov.sh", file=sys.stderr)
            return 2
        new["frontend"] = {"line": w_line, "branch": w_branch}
        new["files"].update(w_files)
        base = (baseline or {}).get("frontend") or {}
        status, fails = gate("frontend", (w_line, w_branch), base, tol)
        if a.web_rc != 0:
            status = "fail"
            fails.append(f"vitest exited {a.web_rc}")
        print(f"cov: frontend {w_line:.2f}% line · {w_branch:.2f}% branch"
              + (f" (baseline {base['line']:.2f} · {base['branch']:.2f}, tolerance {tol})" if base else " (no baseline)"))
        for line in report_files("frontend/", w_files, base_files):
            print(line)
        write_detail(COV / "web" / "report-web.json",
                     [_area("frontend", (w_line, w_branch), base, True)], w_files, base_files)
        for f in fails:
            print(f"cov: FAIL: {f}")
        if baseline is None and status == "pass":
            status = "warn"
        metrics = {"line": w_line, "branch": w_branch, "tests_rc": a.web_rc}
        if base:
            metrics["delta"] = round(w_line - base["line"], 2)
        result.write_result("cov-web", status, f"{w_line:.2f}% line · {w_branch:.2f}% branch",
                            metrics, baseline=base.get("line"), artifact="coverage-frontend")
        worst = max(worst, 1 if status == "fail" else 0)

    if a.write_baseline:
        if a.part != "all" or a.tests_rc or a.web_rc:
            print("cov: --write-baseline needs --part all and green tests", file=sys.stderr)
            return 1
        import subprocess
        sha = subprocess.run(["git", "rev-parse", "main"], cwd=ROOT, capture_output=True,
                             text=True).stdout.strip()
        out = {"gateway": new["gateway"], "frontend": new["frontend"], "agent": new["agent"],
               "tolerance": 0.5, "commit": sha,
               "files": dict(sorted(new["files"].items()))}
        Path(a.write_baseline).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        print(f"cov: wrote baseline {a.write_baseline}")
    return worst


if __name__ == "__main__":
    sys.exit(main())
