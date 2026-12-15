#!/usr/bin/env python3
"""Configuration home check (spec 001, T075, FR-061 to FR-064, research R18). Standard library.

usage: confgate.py [--root DIR] [--ruff BIN] [--seconds N]
       confgate.py --self-test

1. Environment reads: runs ruff TID251 with scripts/quality/ruff-config.toml on gateway/app.
   Each read outside gateway/app/config.py is matched against config-baseline.json by
   (file, line_sha, occurrence). A read with no entry is new (fail); an entry with no read is
   stale (warn) (FR-062). ruff resolves imports, so `from os import environ` is caught; text
   inside strings is not code, so an embedded install script is not reported.
2. Doc parity: names passed to _str, _num and _secret in config.py (read with ast) must appear
   in docs/CONFIGURATION.md and in .env.example or .env.prod.example, unless doc_exempt lists
   them (FR-063).
Writes result `config` (blocking) and counts only to the log (FR-043).
Exit: 0 pass · 1 new read or undocumented variable · 2 malformed fixture or environment.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import basefile  # noqa: E402
import result  # noqa: E402

ROOT = HERE.parent.parent
HOMES = "tests/fixtures/quality/config-homes.json"
BASELINE = "tests/fixtures/quality/config-baseline.json"
DEFERRED = "tests/fixtures/quality/deferred-targets.json"
SELFTEST = ROOT / "tests/fixtures/quality/config-selftest"
RUFF_CONFIG = HERE / "ruff-config.toml"
HOME = "gateway/app/config.py"
HELPERS = ("_str", "_num", "_secret")
DOCS = "docs/CONFIGURATION.md"
EXAMPLES = (".env.example", ".env.prod.example")
OUT = result.QA_DIR / "sql"


class Bad(Exception):
    pass


def line_sha(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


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


def check_homes(h) -> None:
    if not isinstance(h, dict) or h.get("v") != 1:
        raise Bad("config-homes.json: needs v 1")
    if h.get("readers") != [HOME]:
        raise Bad(f"config-homes.json: readers must be exactly [\"{HOME}\"] (constitution Factor 3)")
    for e in h.get("doc_exempt", []):
        if not re.fullmatch(r"WEBTERM_[A-Z0-9_]+", str(e.get("var", ""))):
            raise Bad(f"config-homes.json: doc_exempt var {e.get('var')!r} is not a WEBTERM_* name")
        if len(str(e.get("reason", ""))) < 20:
            raise Bad(f"config-homes.json: doc_exempt {e['var']}: reason shorter than 20 chars")


def check_baseline(entries, deferred) -> None:
    if not isinstance(entries, list):
        raise Bad("config-baseline.json: must be an array")
    targets = {d.get("target") for d in deferred if d.get("method") == "config"}
    for i, e in enumerate(entries):
        for f in ("file", "line_sha"):
            if not e.get(f):
                raise Bad(f"config-baseline.json[{i}]: {f} missing")
        if len(str(e.get("reason", ""))) < 20:
            raise Bad(f"config-baseline.json[{i}]: reason shorter than 20 chars")
        if e.get("deferred") not in targets:
            raise Bad(f"config-baseline.json[{i}]: deferred {e.get('deferred')!r} has no Deferred target "
                      "with method config")


def env_reads(root: Path, ruff: str):
    """ruff TID251 findings under gateway/app, as {file, line, line_sha, occurrence}."""
    if not (root / "gateway/app").is_dir():
        return []
    p = subprocess.run([ruff, "check", "--config", str(RUFF_CONFIG), "--output-format", "json", "--no-cache",
                        "--exit-zero", "gateway/app"], cwd=root, capture_output=True, text=True)
    if p.returncode != 0:
        raise Bad(f"ruff failed (exit {p.returncode})")
    reads, seen = [], Counter()
    for f in sorted(json.loads(p.stdout or "[]"), key=lambda f: (f["filename"], f["location"]["row"],
                                                                 f["location"]["column"])):
        if f.get("code") != "TID251":
            continue
        rel = Path(f["filename"]).resolve().relative_to(root.resolve()).as_posix()
        if rel == HOME:
            continue
        row = f["location"]["row"]
        text = (root / rel).read_text(encoding="utf-8").splitlines()[row - 1]
        k = (rel, line_sha(text))
        reads.append({"file": rel, "line": row, "line_sha": k[1], "occurrence": seen[k]})
        seen[k] += 1
    return reads


def config_vars(root: Path):
    p = root / HOME
    if not p.is_file():
        return []
    names = []
    for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in HELPERS
                and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            names.append(node.args[0].value)
    return sorted(set(names))


def undocumented(root: Path, names, exempt):
    def text(rel):
        p = root / rel
        return p.read_text(encoding="utf-8") if p.is_file() else ""
    docs = text(DOCS)
    examples = "\n".join(text(r) for r in EXAMPLES)
    out = []
    for n in names:
        word = re.compile(r"(?<![A-Z0-9_])" + re.escape(n) + r"(?![A-Z0-9_])")
        gaps = [w for w, t in (("docs", docs), ("examples", examples)) if not word.search(t)]
        if gaps and n not in exempt:
            out.append((n, gaps))
    return out


def gate(root: Path, ruff: str, homes: dict, entries):
    reads = env_reads(root, ruff)
    keys = {(e["file"], e["line_sha"], int(e.get("occurrence", 0))) for e in entries}
    found = {(r["file"], r["line_sha"], r["occurrence"]) for r in reads}
    new = [r for r in reads if (r["file"], r["line_sha"], r["occurrence"]) not in keys]
    stale = [k for k in keys if k not in found]
    names = config_vars(root)
    exempt = {e["var"] for e in homes.get("doc_exempt", [])}
    undoc = undocumented(root, names, exempt)
    unused_exempt = sorted(exempt - set(names))
    return reads, new, stale, names, undoc, unused_exempt


def self_test(ruff: str, homes: dict) -> int:
    want = {"outside": 1, "alias": 1, "undoc": 1, "clean": 0}
    bad = 0
    for case, exp in want.items():
        reads, new, _, _, undoc, _ = gate(SELFTEST / case, ruff, {"v": 1, "readers": [HOME], "doc_exempt": []}, [])
        got = 1 if new or undoc else 0
        ok = got == exp
        bad += not ok
        print(f"confgate: self-test {case}: {'ok' if ok else 'FAILED'} "
              f"(exit {got}, {len(new)} new read(s), {len(undoc)} undocumented)")
    return 0 if bad == 0 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Configuration home check")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--ruff", default="ruff")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    found = shutil.which(a.ruff)
    if not found:
        print(f"confgate: ruff not found ({a.ruff}); pass --ruff or put ruff on PATH", file=sys.stderr)
        return 2
    a.ruff = str(Path(found).absolute())   # ruff runs with cwd = --root
    t0 = time.monotonic()
    try:
        homes = load_json(HOMES, None)
        if homes is None:
            raise Bad("config-homes.json is missing")
        check_homes(homes)
        entries = load_json(BASELINE, [])
        check_baseline(entries, json.loads((ROOT / DEFERRED).read_text(encoding="utf-8")))
        if a.self_test:
            return self_test(a.ruff, homes)
        root = Path(a.root)
        reads, new, stale, names, undoc, unused_exempt = gate(root, a.ruff, homes, entries)
    except Bad as e:
        print(f"confgate: {e}", file=sys.stderr)
        return 2
    secs = round(time.monotonic() - t0, 1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "config.json").write_text(json.dumps(
        {"new_reads": [{k: r[k] for k in ("file", "line")} for r in new],
         "stale": [{"file": f, "line_sha": s, "occurrence": o} for f, s, o in stale],
         "undocumented": [{"var": n, "missing_from": g} for n, g in undoc],
         "unused_exempt": unused_exempt}, indent=1), encoding="utf-8")
    print(f"confgate: env reads {len(reads)} · new {len(new)} · baselined {len(reads) - len(new)} · "
          f"stale {len(stale)} · vars {len(names)} · undocumented {len(undoc)} · {secs} s")
    too_slow = secs > 30
    if too_slow:
        print("confgate: the run took over 30 s (SC-014)")
    status = "fail" if new or undoc or too_slow else ("warn" if stale or unused_exempt else "pass")
    result.write_result("config", status, f"{len(new)} new reads · {len(undoc)} undocumented",
                        {"env_reads": len(reads), "env_new": len(new), "env_baselined": len(reads) - len(new),
                         "vars": len(names), "undocumented": len(undoc)},
                        artifact="sql", seconds=secs)
    print(f"confgate: {status}")
    return 1 if status == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
