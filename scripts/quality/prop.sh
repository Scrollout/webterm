#!/bin/sh
# qa:prop — property suites under tests/prop/ (spec 001, T044, FR-014 to FR-018, research R4).
#
# usage: scripts/quality/prop.sh [ci]
#   Runs every tests/prop/*_prop.py (this script is their only runner list, constitution III)
#   with QA_PROFILE=ci (deterministic: derandomize, 500 examples), a 420 s timeout per suite
#   and a fresh WEBTERM_DATA_DIR each. Suite output goes to .qa/prop/<suite>.log only.
#   propgate.py then compares findings with tests/fixtures/quality/prop-findings.json.
#   The fuzz profile runs through fuzz.sh, not here.
# These suites test the product; they never change it. A failing property is a finding.
# Exit: 0 pass/warn · 1 fail · 2 environment missing.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2
case "${1:-ci}" in ci) ;; *) echo "usage: $0 [ci]  (fuzz: scripts/quality/fuzz.sh)" >&2; exit 2 ;; esac

if [ -n "${QA_PY:-}" ]; then py=$QA_PY
elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python
else py=python3
fi
"$py" -c "import hypothesis" 2>/dev/null || {
    echo "prop: Hypothesis is missing. Run: $py -m pip install --require-hashes -r scripts/quality/requirements.txt" >&2
    exit 2; }
QA_T0=${QA_T0:-$(date +%s)}
export QA_T0 QA_PROFILE=ci

out=.qa/prop
rm -rf "$out"
mkdir -p "$out"
n=0
failed=0
for f in tests/prop/*_prop.py; do
    [ -e "$f" ] || continue
    n=$((n + 1))
    s=$(basename "$f" .py)
    data=$(mktemp -d)
    WEBTERM_DATA_DIR=$data QA_PROP_OUT=$out timeout 420 "$py" -W ignore "$f" > "$out/$s.log" 2>&1
    rc=$?
    rm -rf "$data"
    if [ "$rc" -ne 0 ] || [ ! -s "$out/$s.json" ]; then
        # an orphan or broken suite: it did not run, so it can't pass (exit 124 = timeout)
        echo "prop: $s did not run (exit $rc; see $out/$s.log)"
        failed=$((failed + 1))
    fi
done
if [ "$n" -eq 0 ]; then
    echo "prop: no tests/prop/*_prop.py suites found" >&2
    exit 2
fi
"$py" scripts/quality/propgate.py --suites "$n" --failed-suites "$failed"
