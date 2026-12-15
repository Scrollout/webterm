#!/bin/sh
# qa:cov — coverage for the hermetic suite and the frontend, then the gate
# (spec 001, User Story 1, research R1 R2 R3).
#
# usage: scripts/quality/cov.sh [--part py|web|all] [--with-local]
#   --part py     gateway + agent (CI job cov-py)
#   --part web    frontend (CI job cov-web)
#   --with-local  local only, never in CI: also run the `local` group (needs tmux and
#                 the real agent). It adds to the agent figure only and never gates (FR-004a).
#
# Exit: 0 ok · 1 tests or gate failed · 2 environment missing (the fix is printed).
# Writes only under .qa/ (exclude it once: echo .qa/ >> .git/info/exclude).
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2

part=all
with_local=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --part) part=${2:-}; shift 2 || { echo "cov: --part needs py|web|all" >&2; exit 2; } ;;
        --part=*) part=${1#--part=}; shift ;;
        --with-local) with_local=1; shift ;;
        *) echo "usage: $0 [--part py|web|all] [--with-local]" >&2; exit 2 ;;
    esac
done
case "$part" in py|web|all) ;; *) echo "cov: --part must be py, web or all" >&2; exit 2 ;; esac
if [ "$with_local" = 1 ] && [ -n "${CI:-}" ]; then
    echo "cov: --with-local is for local runs only (it needs tmux and the real agent)" >&2
    exit 2
fi

if [ -n "${QA_PY:-}" ]; then py=$QA_PY
elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python
else py=python3
fi
QA_PY=$py
QA_ROOT=$root
QA_T0=${QA_T0:-$(date +%s)}
export QA_PY QA_ROOT QA_T0

gate_args="--part $part"
[ "${QA_ALLOW_MISSING_BASELINE:-}" = 1 ] && [ -z "${CI:-}" ] && gate_args="$gate_args --allow-missing-baseline"
mkdir -p .qa/cov

if [ "$part" != web ]; then
    if ! "$py" -c 'import coverage' 2>/dev/null; then
        echo "cov: '$py' has no coverage.py. Install the QA pins:" >&2
        echo "  $py -m pip install --require-hashes -r scripts/quality/requirements.txt" >&2
        exit 2
    fi
    rm -f .qa/cov/.coverage .qa/cov/.coverage.* .qa/cov/gateway.json .qa/cov/agent.json
    echo "cov: running scripts/run-tests.sh ci under coverage"
    # tee the log: the gate reads the RUN-TESTS-SUMMARY line (coverage-incompatible suites)
    { PY=scripts/quality/pycov sh scripts/run-tests.sh ci; echo $? > .qa/cov/rc_ci; } 2>&1 | tee .qa/cov/run-tests.log
    rc_ci=$(cat .qa/cov/rc_ci)
    # run-tests.sh exits 2 for a missing interpreter or dependency: that is the environment.
    [ "$rc_ci" = 2 ] && exit 2
    rc_local=0
    if [ "$with_local" = 1 ]; then
        echo "cov: running scripts/run-tests.sh local under coverage (agent figure only)"
        PY=scripts/quality/pycov sh scripts/run-tests.sh local
        rc_local=$?
        echo "cov: local group exit code $rc_local (reported, not gated)"
    fi
    rcf=scripts/quality/coveragerc
    "$py" -m coverage combine --rcfile="$rcf" -q || { echo "cov: no coverage data was written" >&2; exit 1; }
    "$py" -m coverage json --rcfile="$rcf" -q --include='gateway/app/*' -o .qa/cov/gateway.json || exit 1
    "$py" -m coverage json --rcfile="$rcf" -q --include='agent/*' -o .qa/cov/agent.json || exit 1
    gate_args="$gate_args --tests-rc $rc_ci --tests-log .qa/cov/run-tests.log --local-included $with_local"
fi

if [ "$part" != py ]; then
    if [ ! -d frontend/node_modules ]; then
        echo "cov: frontend/node_modules is missing. Run: (cd frontend && npm ci --ignore-scripts)" >&2
        exit 2
    fi
    pin=$("$py" - <<'EOF'
import json, sys
p = json.load(open("scripts/quality/npm-pins.json"))["@vitest/coverage-v8"]
if not str(p.get("reason", "")).strip():
    sys.exit("npm-pins.json: @vitest/coverage-v8 has no reason (Constitution IV)")
print(p["version"])
EOF
) || exit 2
    echo "cov: installing @vitest/coverage-v8@$pin (no save, no scripts)"
    (cd frontend && npm i --no-save --ignore-scripts --no-audit --no-fund "@vitest/coverage-v8@$pin" >/dev/null) || {
        echo "cov: npm could not install @vitest/coverage-v8@$pin" >&2; exit 2; }
    "$py" - <<'EOF' || exit 2
import json, sys
want = json.load(open("scripts/quality/npm-pins.json"))["@vitest/coverage-v8"]
got = json.load(open("frontend/node_modules/.package-lock.json"))["packages"].get(
    "node_modules/@vitest/coverage-v8", {})
if got.get("version") != want["version"] or got.get("integrity") != want["integrity"]:
    sys.exit("cov: @vitest/coverage-v8 version or integrity differs from npm-pins.json (FR-040)")
EOF
    rm -rf .qa/cov/web
    echo "cov: running vitest with v8 coverage"
    (cd frontend && npx vitest run --reporter=dot --coverage.enabled --coverage.provider=v8 \
        --coverage.include='src/**/*.{ts,tsx}' \
        --coverage.reporter=json-summary --coverage.reporter=json \
        --coverage.reportsDirectory=../.qa/cov/web)
    gate_args="$gate_args --web-rc $?"
fi

# shellcheck disable=SC2086 # gate_args holds separate flags on purpose
"$py" scripts/quality/covgate.py $gate_args
