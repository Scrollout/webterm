#!/bin/sh
# qa:fuzz — time-boxed fuzz campaign over the property suites (spec 001, T047, FR-017,
# FR-027, FR-038, FR-043, FR-047, research R5, SC-005).
#
# usage: scripts/quality/fuzz.sh [--minutes N]      (default 30 per suite)
#   1. restore the corpus: unseal .qa/fuzz/db.sealed (qa-corpus key) into .qa/fuzz/db;
#   2. run each tests/prop/*_prop.py with QA_PROFILE=fuzz (random seed per run) in a loop
#      until its time box ends; a fresh WEBTERM_DATA_DIR per run;
#   3. collect new findings (not in prop-findings.json) into .qa/fuzz/crashes.json;
#   4. re-seal the corpus; write result `fuzz`.
# All suite output goes to .qa/fuzz/<suite>.log. The console shows only
# `crash found, triage pending` or `no crash` per suite, never a handler name (FR-045).
# Locally without QA_CORPUS_KEY: the corpus stays plain in .qa/fuzz/db, nothing is sealed.
# Exit: 0 no new crash · 1 new crash · 2 environment missing.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2

minutes=30
while [ "$#" -gt 0 ]; do
    case "$1" in
        --minutes) minutes=${2:-}; shift 2 || true ;;
        --minutes=*) minutes=${1#--minutes=}; shift ;;
        *) echo "usage: $0 [--minutes N]" >&2; exit 2 ;;
    esac
done
case "$minutes" in ''|*[!0-9]*) echo "fuzz: --minutes needs a whole number" >&2; exit 2 ;; esac

if [ -n "${QA_PY:-}" ]; then py=$QA_PY
elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python
else py=python3
fi
"$py" -c "import hypothesis" 2>/dev/null || { echo "fuzz: Hypothesis is missing" >&2; exit 2; }
QA_T0=${QA_T0:-$(date +%s)}
export QA_T0 QA_PROFILE=fuzz QA_SHOW_INPUT=0

fz=.qa/fuzz
mkdir -p "$fz"
rm -rf "$fz/db" "$fz/runs" "$fz/crashes.json" "$fz"/*.log
mkdir -p "$fz/runs"
if [ -n "${QA_CORPUS_KEY:-}" ] && [ -s "$fz/db.sealed" ]; then
    "$py" scripts/quality/seal.py unseal --label qa-corpus "$fz/db.sealed" - | tar -C "$fz" -xf - \
        || { echo "fuzz: the corpus could not be unsealed; starting a fresh one"; rm -rf "$fz/db"; }
fi
mkdir -p "$fz/db"

n=0
for f in tests/prop/*_prop.py; do
    [ -e "$f" ] || continue
    n=$((n + 1))
    s=$(basename "$f" .py)
    end=$(( $(date +%s) + minutes * 60 ))
    runs=0
    while [ "$(date +%s)" -lt "$end" ]; do
        runs=$((runs + 1))
        left=$(( end - $(date +%s) ))
        [ "$left" -lt 5 ] && break
        data=$(mktemp -d)
        # each run: bounded examples, so it ends and reports; the loop fills the time box
        WEBTERM_DATA_DIR=$data QA_PROP_OUT="$fz/runs/$s-$runs" QA_FUZZ_EXAMPLES=${QA_FUZZ_EXAMPLES:-5000} \
            timeout "$left" "$py" -W ignore "$f" >> "$fz/$s.log" 2>&1
        rm -rf "$data"
    done
    if "$py" - "$fz/runs" "$s" <<'EOF'
import glob, json, sys
d, s = sys.argv[1:]
hit = any(p.get("status") == "finding"
          for f in glob.glob(f"{d}/{s}-*/{s}.json") for p in json.load(open(f))["properties"])
sys.exit(0 if hit else 1)
EOF
    then echo "fuzz: suite $n: finding(s) recorded, checked against the baseline"
    else echo "fuzz: suite $n: no crash ($runs run(s))"
    fi
done

"$py" - "$fz" "$n" "$minutes" <<'EOF'
import glob, json, os, sys
sys.path.insert(0, "scripts/quality")
import basefile, propgate, result
fz, n, minutes = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
base = json.loads(basefile.read(propgate.BASELINE, allow_missing=True))
deferred = json.loads(basefile.read(propgate.DEFERRED, allow_missing=True))
keys, _, errors = propgate.check_baseline(base, deferred)
crashes, seen, runs, cases = [], set(), 0, 0
run_url = ""
if os.environ.get("GITHUB_RUN_ID"):
    run_url = "%s/%s/actions/runs/%s" % (os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
                                         os.environ.get("GITHUB_REPOSITORY", ""), os.environ["GITHUB_RUN_ID"])
for f in sorted(glob.glob(f"{fz}/runs/*/*.json")):
    rep = json.load(open(f))
    runs += 1
    for p in rep["properties"]:
        cases += int(p.get("cases", 0))
        k = (p["suite"], p["property"])
        if p.get("status") != "finding" or k in keys or (k + (p.get("exception"),)) in seen:
            continue
        seen.add(k + (p.get("exception"),))
        crashes.append({"topic": p["suite"], "property": p["property"], "exception": p.get("exception"),
                        "input_repr": p.get("input", ""), "seed": rep.get("seed"),
                        "commit": result._commit(),
                        "run_url": run_url})
json.dump(crashes, open(f"{fz}/crashes.json", "w"), indent=1)
os.chmod(f"{fz}/crashes.json", 0o600)
status = "fail" if crashes or errors else "pass"
head = "crash found, triage pending" if crashes else f"{n} targets · {runs} runs · no new crash"
result.write_result("fuzz", status, head[:60],
                    {"targets": n, "runs": runs, "cases": cases, "new_crashes": len(crashes),
                     "minutes_per_target": minutes},
                    artifact="fuzz-corpus", sealed=bool(os.environ.get("QA_CORPUS_KEY")))
print("fuzz: crash found, triage pending" if crashes else "fuzz: no crash")
sys.exit(1 if crashes else 0)
EOF
rc=$?

if [ -n "${QA_CORPUS_KEY:-}" ]; then
    tar -C "$fz" -cf - db | "$py" scripts/quality/seal.py seal --label qa-corpus - "$fz/db.sealed.new" \
        && mv "$fz/db.sealed.new" "$fz/db.sealed" && rm -rf "$fz/db" \
        || { echo "fuzz: sealing failed; the plain corpus is removed, nothing leaves the job" >&2
             rm -rf "$fz/db"; exit 2; }
    echo "fuzz: corpus sealed (qa-corpus key)"
fi
exit $rc
