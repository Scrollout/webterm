#!/bin/sh
# qa:formal — TLA+ models checked by TLC (spec 001, T056, FR-023 to FR-026, FR-040, research R8).
#
# usage: scripts/quality/formal.sh [--deep]
#
# For each tests/formal/<protocol>/: TLC on MC.cfg (or MC-deep.cfg with --deep, when present)
# must report no violation, and TLC on Broken.cfg (one BUG_* guard removed) must report an
# invariant violation. Each run is under `timeout` (120 s per change, 1800 s deep).
# The models describe the product's protocols; they never change product code. A violation
# of MC.cfg is a design finding: it is reported, and recorded in deferred-targets.json (FR-031).
# Writes .qa/formal/report.json, one log per run, and result `formal` (or `formal-deep`).
# Exit: 0 every model holds and every bug is caught · 1 otherwise · 2 environment missing.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2

# why: TLC model checker for TLA+; no Python equivalent for exhaustive interleaving checks
# (Constitution IV). Pinned release v1.7.4 (2024-08-05), not v1.8.0 (published the day this
# was written); the jar is verified against this SHA-256 before every use (FR-040).
TLA_URL=https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar
TLA_SHA256=936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88

deep=0
[ "${1:-}" = "--deep" ] && deep=1
if [ "$deep" = 1 ]; then method=formal-deep; limit=1800; else method=formal; limit=120; fi

java=${QA_JAVA:-java}
command -v "$java" >/dev/null 2>&1 || { echo "formal: Java 17+ is missing (set QA_JAVA or install Temurin 21)" >&2; exit 2; }
if [ -n "${QA_PY:-}" ]; then py=$QA_PY; elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python; else py=python3; fi

out=$root/.qa/formal
rm -rf "$out"
mkdir -p "$out"
cache=${QA_FORMAL_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/evershell-qa}
mkdir -p "$cache"
jar=$cache/tla2tools-1.7.4.jar
if ! echo "$TLA_SHA256  $jar" | sha256sum -c - >/dev/null 2>&1; then
    rm -f "$jar"
    curl -fsSL --retry 3 -o "$jar.part" "$TLA_URL" || { echo "formal: download failed" >&2; exit 2; }
    if ! echo "$TLA_SHA256  $jar.part" | sha256sum -c - >/dev/null 2>&1; then
        rm -f "$jar.part"
        echo "formal: tla2tools.jar checksum mismatch; refusing to run it" >&2
        exit 2
    fi
    mv "$jar.part" "$jar"
fi

tmp=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/qa-formal.XXXXXX") || exit 2
trap 'rm -rf "$tmp"' EXIT INT TERM

# run_tlc <dir> <spec> <cfg> <log>: prints "<exit> <seconds>"
run_tlc() {
    t0=$(date +%s)
    (cd "$1" && timeout "$limit" "$java" -XX:+UseParallelGC -Xss4m -cp "$jar" tlc2.TLC \
        -config "$3" -workers auto -deadlock -cleanup -metadir "$tmp/meta-$$-$(date +%s%N)" \
        -nowarning "$2" > "$4" 2>&1)
    rc=$?
    echo "$rc $(( $(date +%s) - t0 ))"
}

n=0
for d in tests/formal/*/; do
    [ -d "$d" ] || continue
    p=$(basename "$d")
    spec=$(cd "$d" && ls ./*.tla 2>/dev/null | head -1)
    spec=${spec#./}
    [ -n "$spec" ] || { echo "formal: $p: no .tla file" >&2; continue; }
    mc=MC.cfg
    [ "$deep" = 1 ] && [ -f "$d/MC-deep.cfg" ] && mc=MC-deep.cfg
    r=$(run_tlc "$d" "$spec" "$mc" "$out/$p-mc.log")
    mc_rc=${r% *}; mc_s=${r#* }
    r=$(run_tlc "$d" "$spec" Broken.cfg "$out/$p-broken.log")
    br_rc=${r% *}; br_s=${r#* }
    printf '%s\t%s\t%s\t%s\t%s\n' "$p" "$mc_rc" "$mc_s" "$br_rc" "$br_s" >> "$tmp/runs.tsv"
    n=$((n + 1))
done
[ "$n" -gt 0 ] || { echo "formal: no model under tests/formal/" >&2; exit 2; }

"$py" - "$tmp/runs.tsv" "$out" "$method" "$limit" <<'EOF'
import json, re, sys
sys.path.insert(0, "scripts/quality")
import result

runs, out, method, limit = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])

def parse(log):
    t = open(log, encoding="utf-8", errors="replace").read()
    g = re.findall(r"([\d,]+) states generated, ([\d,]+) distinct states found", t)
    dep = re.findall(r"depth of the complete state graph search is (\d+)", t)
    viol = re.findall(r"Error: Invariant (\w+) is violated", t)
    ok = "Model checking completed. No error has been found." in t
    num = lambda s: int(s.replace(",", ""))
    return {"states": num(g[-1][0]) if g else None, "distinct": num(g[-1][1]) if g else None,
            "depth": int(dep[-1]) if dep else None, "violated": viol[0] if viol else None, "ok": ok,
            "trace_steps": len(re.findall(r"^State \d+:", t, re.M))}

report, bad = [], []
for line in open(runs, encoding="utf-8"):
    p, mc_rc, mc_s, br_rc, br_s = line.rstrip("\n").split("\t")
    m, b = parse(f"{out}/{p}-mc.log"), parse(f"{out}/{p}-broken.log")
    mc = "pass" if int(mc_rc) == 0 and m["ok"] and not m["violated"] else (
        "timeout" if int(mc_rc) == 124 else "fail")
    # caught only by an invariant violation, never by a parse error, a timeout or a deadlock
    broken = "caught" if b["violated"] else ("timeout" if int(br_rc) == 124 else "missed")
    rec = {"protocol": p, "states": m["states"], "distinct": m["distinct"], "depth": m["depth"],
           "seconds": int(mc_s), "mc": mc, "mc_violated": m["violated"],
           "broken": broken, "broken_invariant": b["violated"], "broken_trace_steps": b["trace_steps"],
           "broken_seconds": int(br_s)}
    report.append(rec)
    if mc != "pass" or broken != "caught":
        bad.append(p)
    print(f"formal: {p}: MC {mc}"
          + (f" ({rec['distinct']} distinct states, depth {rec['depth']}, {rec['seconds']} s)" if mc == "pass" else
             (f" — invariant {m['violated']} violated (design finding)" if m["violated"] else ""))
          + f" · Broken {broken}" + (f" ({b['violated']}, {b['trace_steps']}-step trace)" if b["violated"] else ""))
json.dump(report, open(f"{out}/report.json", "w"), indent=1)
held = sum(r["mc"] == "pass" for r in report)
caught = sum(r["broken"] == "caught" for r in report)
status = "pass" if not bad else "fail"
result.write_result(method, status, f"{held}/{len(report)} hold · {caught}/{len(report)} bugs caught",
                    {"models": len(report), "hold": held, "caught": caught,
                     "max_seconds": max(r["seconds"] for r in report),
                     "distinct_states": sum(r["distinct"] or 0 for r in report)},
                    artifact=method)
print(f"formal: {status}")
sys.exit(0 if status == "pass" else 1)
EOF
