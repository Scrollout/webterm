#!/usr/bin/env python3
"""SQL placement gate (spec 001, T067, FR-049 to FR-053, research R15). Standard library only.

usage: sqlgate.py --semgrep <out.json> [--root DIR] [--crosscheck <counts.tsv>] [--seconds N]
       sqlgate.py --self-test

Reads Semgrep's --json output (rules in scripts/quality/semgrep/sql.yml) and the home map
tests/fixtures/quality/sql-homes.json, and labels every SQL site:
  in-home       the file is under a home's globs (and no exclusive home claims the text)
  outside-home  no home, or text an `exclusive` home claims, outside that home's globs
  formatted     SQL text built with an f-string, %, .format() or +
  baselined     an outside-home or formatted site listed in sql-baseline.json (base branch)
Exit 1 on any outside-home or formatted site not in the baseline, or a cross-check difference.
Exit 2 on a malformed home map or baseline. The product is tested, never changed.
Writes .qa/sql/sites.json (artifact: file, line, rule, status, home) and only counts to the log
(FR-043); writes result `sql`.
--crosscheck: per-file `grep` call counts (file<TAB>count), compared with the distinct
(file, start line) pairs of `sql-call` sites; differences not in crosscheck_known fail.
"""
from __future__ import annotations

import argparse
import hashlib
import json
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

ROOT = HERE.parent.parent
HOMES = "tests/fixtures/quality/sql-homes.json"
BASELINE = "tests/fixtures/quality/sql-baseline.json"
DEFERRED = "tests/fixtures/quality/deferred-targets.json"
RULES = HERE / "semgrep" / "sql.yml"
SELFTEST = ROOT / "tests" / "fixtures" / "quality" / "sql-selftest"
OUT = result.QA_DIR / "sql"
PRODUCT_PREFIXES = ("gateway/app/", "agent/", "frontend/src/", "deploy/")
# Files the Dockerfile copies into the image or its deploy kit (data-model SQL home map.excluded).
SHIPPED = ("docker-compose.prod.yml", "deploy.sh", "rollback.sh", "upgrade.sh", "remove.sh",
           "scripts/backup.sh", "scripts/restore.sh", "scripts/cert-check.sh", "scripts/cert-renew.sh",
           "scripts/host-health.sh", "scripts/docker-cleanup.sh", "scripts/authentik-upgrade.sh",
           "agent/ptyd.py", "agent/shell-integration.sh")


class Bad(Exception):
    """The home map or the baseline breaks a rule: exit 2."""


def glob_re(glob: str) -> re.Pattern:
    """`*` and `?` never cross `/`; `**` does."""
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**", i):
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


def matches(path: str, globs) -> bool:
    return any(glob_re(g).match(path) for g in globs)


def line_sha(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def rule_id(check_id: str) -> str:
    return check_id.rsplit(".", 1)[-1]


# deferred-targets.json is read from the working tree: the baseline itself comes from the base
# branch, so a PR cannot add a baselined entry by adding a target, and on the first PR that adds a
# baseline the matching targets exist only in the PR copy.
def load_json(rel: str, default):
    try:
        return json.loads(basefile.read(rel, allow_missing=True))
    except basefile.BaseFileError as e:
        if "does not exist" in str(e):
            return default
        raise Bad(f"{rel}: {e}") from None
    except ValueError as e:
        raise Bad(f"{rel}: not JSON ({e})") from None


def check_homes(h: dict, repo_files) -> None:
    if not isinstance(h, dict) or h.get("v") != 1 or not isinstance(h.get("homes"), list):
        raise Bad("sql-homes.json: needs v 1 and a homes list")
    ids = set()
    for home in h["homes"]:
        hid = home.get("id")
        if not hid or hid in ids:
            raise Bad(f"sql-homes.json: home id missing or repeated: {hid!r}")
        ids.add(hid)
        if home.get("kind") not in ("schema", "queries", "exclusive"):
            raise Bad(f"sql-homes.json: {hid}: bad kind")
        globs = home.get("globs") or []
        if not globs or not all(isinstance(g, str) and g.startswith("gateway/app/") for g in globs):
            raise Bad(f"sql-homes.json: {hid}: globs must be under gateway/app/ (FR-050)")
        pats = home.get("patterns") or []
        if home["kind"] == "exclusive" and not pats:
            raise Bad(f"sql-homes.json: {hid}: an exclusive home needs patterns")
        for p in pats:
            try:
                re.compile(p)
            except re.error:
                raise Bad(f"sql-homes.json: {hid}: bad pattern") from None
    for e in h.get("excluded", []):
        g = e.get("glob")
        if not g:
            raise Bad("sql-homes.json: an excluded entry has no glob")
        if len(str(e.get("reason", ""))) < 20:
            raise Bad(f"sql-homes.json: excluded {g}: reason shorter than 20 chars")
        hit = [f for f in repo_files if matches(f, [g]) and (f.startswith(PRODUCT_PREFIXES) or f in SHIPPED)]
        if hit:
            raise Bad(f"sql-homes.json: excluded {g} matches a product or shipped file: {hit[0]}")
    for k in h.get("crosscheck_known", []):
        if not k.get("file"):
            raise Bad("sql-homes.json: a crosscheck_known entry has no file")
        if not isinstance(k.get("delta"), int) or isinstance(k.get("delta"), bool):
            raise Bad(f"sql-homes.json: crosscheck_known {k.get('file')}: delta must be an integer")
        if len(str(k.get("reason", ""))) < 20:
            raise Bad(f"sql-homes.json: crosscheck_known {k['file']}: reason shorter than 20 chars")


def baseline_key(file, rule, lsha, occ) -> str:
    return f"{file}:{rule}:{lsha[:12]}:{occ}"


def check_baseline(entries, deferred) -> None:
    if not isinstance(entries, list):
        raise Bad("sql-baseline.json: must be an array")
    targets = {t.get("target") for t in deferred if isinstance(t, dict) and t.get("method") == "sql"}
    for i, e in enumerate(entries):
        for f in ("file", "rule", "line_sha"):
            if not e.get(f):
                raise Bad(f"sql-baseline.json: entry {i}: {f} missing")
        if e["rule"] not in ("sql-call", "sql-text", "sql-formatted"):
            raise Bad(f"sql-baseline.json: entry {i}: bad rule")
        if len(str(e.get("reason", ""))) < 20:
            raise Bad(f"sql-baseline.json: entry {i}: reason shorter than 20 chars (FR-052)")
        if not isinstance(e.get("defect"), bool):
            raise Bad(f"sql-baseline.json: entry {i}: defect must be true or false")
        if e["defect"]:
            key = baseline_key(e["file"], e["rule"], e["line_sha"], int(e.get("occurrence", 0)))
            if key not in targets:
                raise Bad(f"sql-baseline.json: entry {i}: defect without a deferred target {key} (method sql)")


def sites_from(semgrep: dict, root: Path, excluded, base=None):
    """Distinct sites with their source text, minus excluded paths. Formatted matches nested
    inside another formatted match (the call form and the literal form) count once."""
    raw, cache = [], {}
    for r in semgrep.get("results", []):
        full = r["path"] if os.path.isabs(r["path"]) else os.path.join(base or os.getcwd(), r["path"])
        path = os.path.relpath(full, root).replace(os.sep, "/")
        if matches(path, excluded):
            continue
        if path not in cache:
            try:
                cache[path] = (root / path).read_bytes()
            except OSError:
                cache[path] = b""
        src = cache[path]
        s, e = r["start"]["offset"], r["end"]["offset"]
        raw.append({"file": path, "rule": rule_id(r["check_id"]), "line": r["start"]["line"],
                    "s": s, "e": e, "text": src[s:e].decode("utf-8", "replace"),
                    "line_text": src.decode("utf-8", "replace").splitlines()[r["start"]["line"] - 1]
                    if src else ""})
    seen, out = set(), []
    fmt = [x for x in raw if x["rule"] == "sql-formatted"]
    for x in sorted(raw, key=lambda x: (x["file"], x["s"], -x["e"], x["rule"])):
        k = (x["file"], x["rule"], x["s"], x["e"])
        if k in seen:
            continue
        seen.add(k)
        if x["rule"] == "sql-formatted" and any(
                y is not x and y["file"] == x["file"] and y["s"] <= x["s"] and x["e"] <= y["e"]
                and (y["s"], y["e"]) != (x["s"], x["e"]) for y in fmt):
            continue
        out.append(x)
    return out


def label(sites, homes):
    exclusive = [h for h in homes if h["kind"] == "exclusive"]
    order = {"exclusive": 0, "schema": 1, "queries": 2}
    for x in sites:
        claimed = None
        if x["rule"] in ("sql-text", "sql-formatted"):
            for h in exclusive:
                if any(re.search(p, x["text"]) for p in h["patterns"]) and not matches(x["file"], h["globs"]):
                    claimed = h
                    break
        home = None
        for h in sorted(homes, key=lambda h: order[h["kind"]]):
            if matches(x["file"], h["globs"]):
                home = h
                break
        if claimed:
            x["status"], x["home"] = "outside-home", claimed["id"]
        elif x["rule"] == "sql-formatted":
            x["status"], x["home"] = "formatted", home["id"] if home else None
        elif home:
            x["status"], x["home"] = "in-home", home["id"]
        else:
            x["status"], x["home"] = "outside-home", None
    # occurrence: index among sites of the same file, rule and line text
    seen = {}
    for x in sites:
        x["line_sha"] = line_sha(x["line_text"])
        k = (x["file"], x["rule"], x["line_sha"])
        x["occurrence"] = seen.get(k, 0)
        seen[k] = x["occurrence"] + 1
    return sites


def apply_baseline(sites, entries):
    keys = {(e["file"], e["rule"], e["line_sha"], int(e.get("occurrence", 0))): e for e in entries}
    used = set()
    for x in sites:
        if x["status"] in ("outside-home", "formatted"):
            k = (x["file"], x["rule"], x["line_sha"], x["occurrence"])
            if k in keys:
                x["was"], x["status"] = x["status"], "baselined"
                used.add(k)
    stale = [e for k, e in keys.items() if k not in used]
    return stale


def crosscheck(sites, counts_file, known, excluded=()):
    """Return (differences, stale_known). counts_file: file<TAB>grep count."""
    sem = {}
    for x in sites:
        if x["rule"] == "sql-call":
            sem.setdefault(x["file"], set()).add(x["line"])
    grep = {}
    for ln in Path(counts_file).read_text(encoding="utf-8").splitlines():
        if "\t" in ln:
            f, n = ln.rsplit("\t", 1)
            f = f[2:] if f.startswith("./") else f
            if not matches(f, excluded):
                grep[f] = int(n)
    kn = {k["file"]: k["delta"] for k in known}
    diffs, ok_known = [], set()
    for f in sorted(set(sem) | set(grep)):
        d = grep.get(f, 0) - len(sem.get(f, ()))
        if d == 0:
            continue
        if kn.get(f) == d:
            ok_known.add(f)
            continue
        diffs.append((f, d))
    stale = [f for f in kn if f not in ok_known]
    return diffs, stale


def run_semgrep(paths, cwd):
    cmd = ["semgrep", "scan", "--metrics=off", "--disable-version-check", "--quiet",
           "--config", str(RULES), "--json", *paths]
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if p.returncode not in (0, 1):
        raise Bad(f"semgrep failed ({p.returncode})")
    return json.loads(p.stdout)


def gate(semgrep, root, homes_doc, entries, counts=None, base=None):
    sites = label(sites_from(semgrep, root, [e["glob"] for e in homes_doc.get("excluded", [])], base),
                  homes_doc["homes"])
    stale = apply_baseline(sites, entries)
    diffs, stale_known = ([], [])
    if counts:
        diffs, stale_known = crosscheck(sites, counts, homes_doc.get("crosscheck_known", []),
                                        [e["glob"] for e in homes_doc.get("excluded", [])])
    return sites, stale, diffs, stale_known


def self_test() -> int:
    homes = json.loads((ROOT / HOMES).read_text(encoding="utf-8"))
    want = {"outside": 1, "formatted": 1, "clean": 0}
    bad = 0
    for case, exp in want.items():
        # copied out of tests/: Semgrep's default ignore list skips test folders
        tmp = Path(tempfile.mkdtemp(prefix="qa-sql-selftest-"))
        d = tmp / case
        shutil.copytree(SELFTEST / case, d)
        sg = run_semgrep(["."], d)
        sites, _, _, _ = gate(sg, d, homes, [], base=d)
        new = [x for x in sites if x["status"] in ("outside-home", "formatted")]
        got = 1 if new else 0
        extra = ""
        if case == "outside" and len(new) < 2:
            got, extra = -1, " (expected both the scripts/ site and the conntypes site)"
        if case == "clean":
            decoys = [x for x in sites if x["file"].endswith("decoy.ts") and x["rule"] == "sql-text"]
            if decoys:
                got, extra = -1, f" ({len(decoys)} sql-text site(s) in the decoy file, H7)"
        ok = got == exp
        bad += not ok
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"sqlgate: self-test {case}: {'ok' if ok else 'FAILED'} "
              f"(exit {exp if ok else got}, {len(new)} new violation(s)){extra}")
    return 0 if bad == 0 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SQL placement gate")
    ap.add_argument("--semgrep")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--crosscheck")
    ap.add_argument("--seconds", type=int)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    try:
        repo_files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                                    text=True).stdout.split()
        homes = load_json(HOMES, None)
        if homes is None:
            raise Bad("sql-homes.json is missing")
        check_homes(homes, repo_files)
        deferred = json.loads((ROOT / DEFERRED).read_text(encoding="utf-8"))
        entries = load_json(BASELINE, [])
        check_baseline(entries, deferred)
        if a.self_test:
            return self_test()
        if not a.semgrep:
            ap.error("--semgrep is required")
        semgrep = json.loads(Path(a.semgrep).read_text(encoding="utf-8"))
        if semgrep.get("errors"):
            raise Bad(f"semgrep reported {len(semgrep['errors'])} error(s)")
        sites, stale, diffs, stale_known = gate(semgrep, Path(a.root), homes, entries, a.crosscheck)
    except Bad as e:
        print(f"sqlgate: {e}", file=sys.stderr)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sites.json").write_text(json.dumps(
        [{k: x[k] for k in ("file", "line", "rule", "status", "home")} for x in sites], indent=0),
        encoding="utf-8")
    c = {s: sum(x["status"] == s for x in sites) for s in ("in-home", "outside-home", "formatted", "baselined")}
    for f, d in diffs:
        print(f"sqlgate: cross-check: {f}: grep and Semgrep differ by {d:+d} call(s)")
    for f in stale_known:
        print(f"sqlgate: cross-check: known difference for {f} no longer matches (stale)")
    print(f"sqlgate: sites {len(sites)} · in home {c['in-home']} · outside home {c['outside-home']} · "
          f"formatted {c['formatted']} · baselined {c['baselined']} · stale {len(stale)}"
          + (f" · {a.seconds} s" if a.seconds is not None else ""))
    too_slow = a.seconds is not None and a.seconds > 120
    if too_slow:
        print("sqlgate: the run took over 120 s (SC-011)")
    new = c["outside-home"] + c["formatted"]
    status = "fail" if new or diffs or too_slow else ("warn" if stale or stale_known else "pass")
    headline = (f"{new} new · {c['baselined']} baselined · {len(sites)} sites" if not diffs
                else f"cross-check differs in {len(diffs)} file(s)")
    result.write_result("sql", status, headline[:60],
                        {"sites": len(sites), "in_home": c["in-home"], "outside_home": c["outside-home"],
                         "formatted": c["formatted"], "baselined": c["baselined"], "stale": len(stale),
                         "crosscheck_diffs": len(diffs)},
                        artifact="sql", seconds=a.seconds)
    print(f"sqlgate: {status}")
    if diffs:
        return 2
    return 1 if status == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
