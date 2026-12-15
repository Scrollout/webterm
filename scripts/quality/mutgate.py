#!/usr/bin/env python3
"""Mutation testing helper and gate (spec 001, T053, FR-019 to FR-022, research R6, SC-006).

prep <module> <session.sqlite> [--week N]
    Before `cosmic-ray exec`: mark as skipped (so no time is spent on them)
    - mutants outside this week's slice (mut-modules.json `slices`; stable hash of
      operator, stripped source line and occurrence, so line moves keep the slice);
    - known equivalent mutants (tests/fixtures/quality/mutation-equivalents.json).
dump <module> <session.sqlite> <out.jsonl>
    Flatten `cosmic-ray dump` into one record per mutant:
    {file, line, operator, occurrence, line_sha, outcome, diff}.
gate
    Read .qa/mut/*.jsonl, drop equivalents, compute per module
      score     = killed / (killed + survived)            (data-model Mutation result)
      score_sc6 = the same with `deferred` survivors (deferred-targets.json, method mut)
                  left out of the denominator               (SC-006)
    compare with mutation-baseline.json (base branch), write result `mut` and
    .qa/mut/report.json. A drop or a module that did not run is `warn`, never `fail`
    (FR-027). With GH_TOKEN and a drop: open or update one public issue per module,
    label `qa:mutation`, listing {file, line, operator} only — no diff (FR-020).

These runs test the product; they never change it. Survivors are findings in the report.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import basefile  # noqa: E402
import result  # noqa: E402

ROOT = HERE.parent.parent
MODULES = HERE / "mut-modules.json"
EQUIV = "tests/fixtures/quality/mutation-equivalents.json"
BASELINE = "tests/fixtures/quality/mutation-baseline.json"
DEFERRED = "tests/fixtures/quality/deferred-targets.json"
OUT = result.QA_DIR / "mut"
LABEL = "qa:mutation"


def slug(module: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", module.lower()).strip("-")


def line_sha(src_lines, line: int) -> str:
    text = src_lines[line - 1].strip() if 0 < line <= len(src_lines) else ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def mutant_key(file, operator, lsha, occurrence) -> str:
    return f"{file}:{operator}:{lsha[:12]}:{occurrence}"


def load_modules() -> dict:
    return json.loads(MODULES.read_text(encoding="utf-8"))["modules"]


def load_equivalents(root: Path):
    try:
        items = json.loads(basefile.read(EQUIV, allow_missing=True))
    except basefile.BaseFileError:
        items = []
    ok = set()
    for e in items if isinstance(items, list) else []:
        if isinstance(e, dict) and len(str(e.get("reason", ""))) >= 20:
            ok.add((e.get("file"), e.get("operator"), e.get("line_sha"), int(e.get("occurrence", 0))))
    return ok


def prep(module: str, session: str, week: int, shard: str = "1/1") -> int:
    from cosmic_ray.work_db import use_db, WorkDB
    from cosmic_ray.work_item import WorkResult, WorkerOutcome
    cfg = load_modules()[module]
    n = max(1, int(cfg.get("slices", 1)))
    si, sn = (int(x) for x in shard.split("/"))
    if not 1 <= si <= sn:
        raise SystemExit(f"mut: bad shard {shard}")
    src = (Path.cwd() / module).read_text(encoding="utf-8").splitlines()
    equiv = load_equivalents(Path.cwd())
    skipped_slice = skipped_eq = kept = 0
    with use_db(session, WorkDB.Mode.open) as db:
        for item in list(db.pending_work_items):
            m = item.mutations[0]
            line = m.start_pos[0]
            lsha = line_sha(src, line)
            key = (module, m.operator_name, lsha, m.occurrence)
            h = int(hashlib.sha256(f"{m.operator_name}|{lsha}|{m.occurrence}".encode()).hexdigest(), 16)
            # slice first (week), then a disjoint shard of the slice (parallel session)
            if h % n != week % n or (h // n) % sn != si - 1:
                db.set_result(item.job_id, WorkResult(output="other slice", worker_outcome=WorkerOutcome.SKIPPED))
                skipped_slice += 1
                continue
            if key in equiv:
                db.set_result(item.job_id, WorkResult(output="equivalent", worker_outcome=WorkerOutcome.SKIPPED))
                skipped_eq += 1
                continue
            kept += 1
    print(f"mut: {module}: shard {si}/{sn}: {kept} mutants this week (slice {week % n + 1}/{n}), "
          f"{skipped_eq} equivalent, {skipped_slice} in other slices or shards")
    return 0


def dump(module: str, session: str, out: str) -> int:
    src = (Path.cwd() / module).read_text(encoding="utf-8").splitlines()
    raw = subprocess.run([sys.executable, "-m", "cosmic_ray.cli", "dump", session],
                         capture_output=True, text=True)
    if raw.returncode != 0:
        raw = subprocess.run(["cosmic-ray", "dump", session], capture_output=True, text=True)
    n = 0
    with open(out, "w", encoding="utf-8") as fh:
        for ln in raw.stdout.splitlines():
            try:
                item, res = json.loads(ln)
            except ValueError:
                continue
            m = item["mutations"][0]
            line = m["start_pos"][0]
            if res is None:
                outcome = "not-run"
            elif res.get("worker_outcome") == "skipped":
                if res.get("output") != "equivalent":
                    continue        # another slice or shard: that session writes it
                outcome = "equivalent"
            elif res.get("worker_outcome") == "normal":
                outcome = res.get("test_outcome") or "unknown"
            else:
                outcome = "timeout" if res.get("worker_outcome") == "abnormal" else res.get("worker_outcome")
            rec = {"file": module, "line": line, "operator": m["operator_name"], "occurrence": m["occurrence"],
                   "line_sha": line_sha(src, line), "outcome": outcome,
                   "diff": (res or {}).get("diff") or ""}
            fh.write(json.dumps(rec) + "\n")
            n += 1
    print(f"mut: {module}: {n} records written")
    return 0 if n else 1


def _deferred_keys():
    try:
        items = json.loads(basefile.read(DEFERRED, allow_missing=True))
    except basefile.BaseFileError:
        items = []
    return {t.get("target") for t in items if isinstance(t, dict) and t.get("method") == "mut"}


def summarise(records, equiv, deferred):
    c = {"killed": 0, "survived": 0, "equivalent": 0, "timeout": 0, "incompetent": 0,
         "not_run": 0, "other_slice": 0}
    survivors = []
    deferred_survivors = 0
    for r in records:
        o = r["outcome"]
        if o == "equivalent" or (r["file"], r["operator"], r["line_sha"], r["occurrence"]) in equiv:
            c["equivalent"] += 1
        elif o == "killed":
            c["killed"] += 1
        elif o == "survived":
            c["survived"] += 1
            survivors.append(r)
            if mutant_key(r["file"], r["operator"], r["line_sha"], r["occurrence"]) in deferred:
                deferred_survivors += 1
        elif o == "timeout":
            c["timeout"] += 1           # a hang the tests stopped: counted apart, as data-model says
        elif o == "incompetent":
            c["incompetent"] += 1
        elif o == "other-slice":
            c["other_slice"] += 1
        else:
            c["not_run"] += 1
    done = c["killed"] + c["survived"]
    score = round(100.0 * c["killed"] / done, 2) if done else None
    d2 = c["killed"] + c["survived"] - deferred_survivors
    score_sc6 = round(100.0 * c["killed"] / d2, 2) if d2 else None
    return c, score, score_sc6, survivors


def _gh(method, path, body=None):
    token = os.environ.get("GH_TOKEN", "")
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    req = urllib.request.Request(api + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}",
                                          "Accept": "application/vnd.github+json", "User-Agent": "qa-mut"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def drop_issue(repo, module, score, base, survivors):
    """One open issue per module (label qa:mutation): {file, line, operator} only, no diff."""
    title = f"mutation: score drop in {module}"
    rows = "\n".join(f"| `{s['file']}` | {s['line']} | `{s['operator']}` |" for s in survivors[:200])
    body = (f"The weekly mutation score of `{module}` fell to {score}% (baseline {base}%).\n\n"
            "Survivors (a test change would have gone unnoticed here):\n\n"
            "| File | Line | Operator |\n|---|---|---|\n" + rows +
            "\n\nThe diffs are in the run's `mut` artifact (14 days). Triage each survivor: "
            "a new property suite that kills it, an equivalent entry, or a deferred target.")
    open_issues = _gh("GET", f"/repos/{repo}/issues?state=open&labels={LABEL}&per_page=100")
    for i in open_issues:
        if i.get("title") == title and "pull_request" not in i:
            _gh("PATCH", f"/repos/{repo}/issues/{i['number']}", {"body": body})
            return "updated"
    _gh("POST", f"/repos/{repo}/issues", {"title": title, "body": body, "labels": [LABEL]})
    return "opened"


def gate() -> int:
    modules = load_modules()
    equiv = load_equivalents(ROOT)
    deferred = _deferred_keys()
    try:
        baseline = json.loads(basefile.read(BASELINE, allow_missing=True))
    except basefile.BaseFileError:
        baseline = {}
    report, drops, not_run, scores = {}, [], [], []
    for module in modules:
        f = OUT / f"{slug(module)}.jsonl"
        records = []
        if f.exists():
            records = [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]
        c, score, score_sc6, survivors = summarise(records, equiv, deferred)
        base = (baseline.get(module) or {}).get("score") if isinstance(baseline, dict) else None
        entry = dict(c, score=score, score_sc6=score_sc6, baseline=base,
                     survivors=[dict({k: s[k] for k in ("file", "line", "operator", "occurrence")},
                                     key=mutant_key(s["file"], s["operator"], s["line_sha"], s["occurrence"]),
                                     line_sha=s["line_sha"], deferred=mutant_key(
                                         s["file"], s["operator"], s["line_sha"], s["occurrence"]) in deferred)
                                for s in survivors])
        if score is None:
            not_run.append(module)
            entry["status"] = "not run"
        else:
            scores.append(score)
            entry["status"] = "drop" if base is not None and score < base else "ok"
            if entry["status"] == "drop":
                drops.append((module, score, base, survivors))
        report[module] = entry
        print(f"mut: {module}: " + ("not run" if score is None else
              f"{score}% (SC-006 {score_sc6}%) · killed {c['killed']} · survived {c['survived']} · "
              f"timeout {c['timeout']} · not reached {c['not_run']}"
              + (f" · baseline {base}%" if base is not None else " · no baseline")))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if drops and os.environ.get("GH_TOKEN") and repo:
        for module, score, base, survivors in drops:
            try:
                print(f"mut: issue {drop_issue(repo, module, score, base, survivors)} for {module}")
            except (urllib.error.URLError, OSError, ValueError) as e:
                print(f"mut: could not open the issue for {module}: {type(e).__name__}", file=sys.stderr)
    status = "warn" if drops or not_run or not baseline else "pass"
    low = min(scores) if scores else 0
    headline = (f"{len(scores)} modules · lowest {low}% · {len(drops)} drops · {len(not_run)} not run"
                if scores else "no module ran")
    result.write_result("mut", status, headline[:60],
                        {"modules": len(modules), "ran": len(scores), "drops": len(drops),
                         "not_run": len(not_run), "lowest": low,
                         "survived": sum(r["survived"] for r in report.values()),
                         "killed": sum(r["killed"] for r in report.values())},
                        artifact="mut")
    print(f"mut: {status}")
    return 0      # never blocks (FR-027)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Mutation testing helper and gate.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prep")
    p.add_argument("module")
    p.add_argument("session")
    p.add_argument("--week", type=int, default=int(dt.date.today().strftime("%V")))
    p.add_argument("--shard", default="1/1", help="i/N: this session's disjoint part of the slice")
    d = sub.add_parser("dump")
    d.add_argument("module")
    d.add_argument("session")
    d.add_argument("out")
    sub.add_parser("gate")
    a = ap.parse_args(argv)
    if a.cmd == "prep":
        return prep(a.module, a.session, a.week, a.shard)
    if a.cmd == "dump":
        return dump(a.module, a.session, a.out)
    return gate()


if __name__ == "__main__":
    sys.exit(main())
