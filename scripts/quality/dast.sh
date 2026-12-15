#!/bin/sh
# qa:dast — DAST against a disposable instance built from this checkout
# (spec 001, User Story 2, T032, research R7, FR-009 to FR-013, FR-038, FR-039).
#
# usage: scripts/quality/dast.sh passive|active [--target URL]
#   passive  anonymous spider + passive scan, probes, GET-only contract test (≤ 5 min)
#   active   + authenticated active scan per account in time-boxed passes, full contract test
#   --target only the built-in app container is allowed; anything else exits 2 (FR-012)
#
# Isolation: the app, the helper and ZAP share one `docker network create --internal`
# network, with no route out. ZAP runs with update checks, add-on updates and news off.
# All tool output goes to .qa/dast/; the log shows counts only (FR-043).
#
# Environment:
#   QA_CORPUS_KEY     seals .qa/dast with the qa-dast key; required on main and tags
#   QA_DAST_DEADLINE  epoch seconds when the job's time limit ends (active pass loop)
#   QA_DAST_IMAGE     reuse a built image instead of building one (local runs)
#   QA_PASS_MINUTES   active scan time box per account and pass (default: from the deadline)
#   QA_PASS_PATHS     OpenAPI paths per pass (default 400: one pass)
#   QA_CONTRACT_MINUTES  active contract test minutes per account (default 3)
# Exit: 0 pass/warn · 1 gate failed · 2 environment missing or target refused.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2

depth=${1:-}
case "$depth" in passive|active) shift ;; *) echo "usage: $0 passive|active [--target URL]" >&2; exit 2 ;; esac
target=http://app:8000
while [ "$#" -gt 0 ]; do
    case "$1" in
        --target) target=${2:-}; shift 2 || true ;;
        --target=*) target=${1#--target=}; shift ;;
        *) echo "dast: unknown option" >&2; exit 2 ;;
    esac
done
if [ "$target" != http://app:8000 ]; then
    echo "dast: refused: the only allowed target is the built-in app container (FR-012)" >&2
    exit 2
fi

# Pinned images (Constitution IV).
# why: OWASP ZAP: free DAST with an automation framework; no stdlib alternative. (2.17.1)
ZAP_IMAGE=ghcr.io/zaproxy/zaproxy@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c
# why: same base as the product image (Dockerfile, runtime stage), nothing new to trust.
PY_IMAGE=python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 || {
    echo "dast: Docker is not available. Install Docker and start the daemon." >&2; exit 2; }
if [ -n "${QA_PY:-}" ]; then py=$QA_PY
elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python
else py=python3
fi
case "${GITHUB_REF:-}" in
    refs/heads/main|refs/tags/v*)
        if [ -z "${QA_CORPUS_KEY:-}" ]; then
            echo "dast: QA_CORPUS_KEY is required on main and tags; nothing is kept in plaintext (FR-039)" >&2
            exit 2
        fi ;;
esac
QA_T0=${QA_T0:-$(date +%s)}
export QA_T0

out=$root/.qa/dast
rm -rf "$out" "$root/.qa/dast-sealed" "$root/.qa/qa-result-dast.json"
mkdir -p "$out/contract"
run_id=qa$$
net=qa-dast-$run_id
app=qa-app-$run_id
zap=qa-zap-$run_id
# Rootless Docker maps container root to the calling user; elsewhere run as the caller.
if docker info --format '{{.SecurityOptions}}' 2>/dev/null | grep -q rootless; then as_me=""
else as_me="--user $(id -u):$(id -g)"
fi

cleanup() {
    docker rm -f "$app" "$zap" >/dev/null 2>&1
    docker network rm "$net" >/dev/null 2>&1
    rm -f "$out/seed.json"            # cookies and TOTP secrets never outlive the run
}
trap cleanup EXIT INT TERM

helper() {   # helper <script> [args]: a stdlib Python script on the scan network
    # shellcheck disable=SC2086 # as_me is empty or one flag pair
    docker run --rm --network "$net" $as_me -v "$root:/repo:ro" -v "$out:/out" \
        -v "$root/.qa/site:/site:ro" -e QA_DAST_DIR=/out -e PYTHONPATH=/site \
        -e QA_CONTRACT_MINUTES="${QA_CONTRACT_MINUTES:-3}" "$PY_IMAGE" "$@"
}

echo "dast: depth $depth"
"$py" scripts/quality/openapi.py --out "$out" || exit 2
if [ ! -d .qa/site/schemathesis ]; then
    echo "dast: installing the QA pins for the helper container (hashes required)"
    "$py" -m pip install -q --require-hashes --no-deps -r scripts/quality/requirements.txt \
        --target .qa/site || exit 2
fi

image=${QA_DAST_IMAGE:-}
if [ -z "$image" ]; then
    image=qa-dast-app:$run_id
    echo "dast: building the image from this checkout"
    docker build -q -t "$image" --build-arg APT_REFRESH="${GITHUB_RUN_ID:-local}" . \
        > "$out/build.log" 2>&1 || { echo "dast: image build failed (see .qa/dast/build.log)" >&2; exit 1; }
fi
docker image inspect --format '{{.Id}}' "$image" > "$out/image-id.txt" 2>/dev/null

docker network create --internal "$net" >/dev/null || exit 2
# the smoke recipe from docker-publish.yml, with the scan host as PUBLIC_URL
docker run -d --name "$app" --network "$net" --network-alias app \
    -e WEBTERM_KEY_IN_VOLUME=1 -e WEBTERM_SETUP_TOKEN=ci-e2e-token \
    -e WEBTERM_PUBLIC_URL=http://app:8000 -e WEBTERM_AGENT_INSECURE=1 \
    -e WEBTERM_ALLOW_LOOPBACK_TARGETS=1 -e WEBTERM_UPDATE_CHECK=0 \
    "$image" >/dev/null || exit 2
up=0
for _ in $(seq 1 60); do
    if helper python -c "import urllib.request;urllib.request.urlopen('http://app:8000/healthz',timeout=2)" 2>/dev/null; then
        up=1; break
    fi
    sleep 1
done
[ "$up" = 1 ] || { docker logs "$app" > "$out/app.log" 2>&1; echo "dast: the app did not start (see .qa/dast/app.log)" >&2; exit 1; }

helper python /repo/scripts/quality/dast_seed.py http://app:8000 || exit 1
helper python /repo/scripts/quality/dast_authz.py http://app:8000
helper python /repo/scripts/quality/dast_ws.py http://app:8000

zaprun() {   # zaprun <plan> <timeout-seconds> [-e VAR=value ...]: one bounded ZAP run
    plan=$1; limit=$2; shift 2
    wrk=$out/zapwrk
    rm -rf "$wrk"; mkdir -p "$wrk"; chmod 0777 "$wrk"
    # ZAP expands ${VAR} only in string fields: write the non-secret values into the plan.
    # The cookie stays an environment variable (-e QA_COOKIE), never in a file.
    sed -e "s|\${QA_ACCOUNT}|${QA_ACCOUNT:-anon}|g" -e "s|\${QA_PASS}|${QA_PASS:-1}|g" \
        -e "s|\${QA_PASS_MINUTES}|${QA_PASS_MINUTES:-2}|g" -e "s|\${QA_OPENAPI}|/zap/wrk/openapi.json|g" \
        "scripts/quality/zap/$plan" > "$wrk/plan.yaml"
    [ -f "$out/openapi-pass.json" ] && cp "$out/openapi-pass.json" "$wrk/openapi.json"
    docker run -d --name "$zap" --network "$net" -v "$wrk:/zap/wrk" "$@" "$ZAP_IMAGE" \
        zap.sh -cmd -silent -autorun /zap/wrk/plan.yaml -config check.onstart=false \
        -config start.checkForUpdates=false -config start.installAddonUpdates=false \
        -config start.installScannerRules=false >/dev/null || return 2
    # ZAP can hang on exit after the plan ends: wait for the result line, then remove it
    end=$(( $(date +%s) + limit ))
    while [ "$(date +%s)" -lt "$end" ]; do
        docker logs "$zap" 2>&1 | grep -q 'Automation plan \(succeeded\|failed\)' && break
        [ "$(docker inspect -f '{{.State.Running}}' "$zap" 2>/dev/null)" = true ] || break
        sleep 3
    done
    docker logs "$zap" > "$out/zap-$plan.log" 2>&1
    docker rm -f "$zap" >/dev/null 2>&1
    for f in "$wrk"/zap-*; do [ -e "$f" ] && cp "$f" "$out/"; done
    grep -q 'Automation plan succeeded' "$out/zap-$plan.log"
}

if [ "$depth" = passive ]; then
    zaprun passive.yaml 300 || echo "dast: the passive ZAP plan did not complete (see .qa/dast/zap-passive.yaml.log)"
else
    deadline=${QA_DAST_DEADLINE:-$(( $(date +%s) + 3600 ))}
    contract_min=${QA_CONTRACT_MINUTES:-3}
    # Time box per account and pass: what is left before the deadline, minus the contract
    # test (3 accounts), 5 minutes for gate and seal, and 3 minutes ZAP start-up per run.
    # The step-up window slides while in use (security.STEPUP_WINDOW, 1 h cap), and each
    # pass renews it, so a pass may be longer than the 5-minute idle TTL.
    left=$(( (deadline - $(date +%s)) / 60 - 3 * contract_min - 5 ))
    pass_min=${QA_PASS_MINUTES:-$(( left / 3 - 3 ))}
    [ "$pass_min" -gt 15 ] && pass_min=15
    [ "$pass_min" -lt 2 ] && pass_min=2
    passes=$("$py" - "$out" "${QA_PASS_PATHS:-400}" <<'EOF2'
import json, math, sys
out, per = sys.argv[1], int(sys.argv[2])
spec = json.load(open(f"{out}/openapi.json"))
paths = sorted(spec["paths"])
n = max(1, math.ceil(len(paths) / per))
for i in range(n):
    part = dict(spec, paths={p: spec["paths"][p] for p in paths[i::n]})
    json.dump(part, open(f"{out}/openapi-p{i + 1}.json", "w"))
print(n)
EOF2
)
    echo "dast: $passes pass(es), $pass_min min per account"
    i=1
    while [ "$i" -le "$passes" ]; do
        # start a pass only if 3 accounts × the time box + 5 minutes still fit (T033)
        need=$(( 3 * (pass_min + 3) * 60 + 300 ))
        if [ $(( $(date +%s) + need )) -gt "$deadline" ]; then
            echo "dast: stopping before pass $i of $passes: not enough job time left"
            break
        fi
        helper python /repo/scripts/quality/dast_seed.py http://app:8000 --renew || exit 1
        cp "$out/openapi-p$i.json" "$out/openapi-pass.json"
        for acct in anon owner viewer; do
            cookie=$("$py" -c "import json;print(json.load(open('$out/seed.json'))['accounts'].get('$acct',{}).get('cookie',''))")
            QA_ACCOUNT=$acct QA_PASS=$i QA_PASS_MINUTES=$pass_min \
                zaprun active.yaml $(( (pass_min + 3) * 60 )) -e QA_COOKIE="$cookie" \
                || echo "dast: pass $i ($acct) did not complete"
        done
        "$py" - "$out" "$i" <<'EOF'
import sys
sys.path.insert(0, "scripts/quality")
import dastgate
from pathlib import Path
pct, _ = dastgate.coverage(Path(sys.argv[1]), f"zap-active-*-p{sys.argv[2]}.har")
print(f"dast: pass {sys.argv[2]} HTTP route coverage {pct}%")
EOF
        i=$(( i + 1 ))
    done
fi

helper sh /repo/scripts/quality/apicontract.sh "$depth"

sealed=""
[ -n "${QA_CORPUS_KEY:-}" ] && sealed=--sealed
"$py" scripts/quality/dastgate.py --depth "$depth" $sealed
rc=$?

if [ -n "${QA_CORPUS_KEY:-}" ]; then
    mkdir -p .qa/dast-sealed
    rm -f "$out/seed.json"
    tar -C .qa -cf - --exclude='dast/zapwrk' dast \
        | "$py" scripts/quality/seal.py seal --label qa-dast - .qa/dast-sealed/dast.tar.qaseal || exit 2
    echo "dast: detail sealed (qa-dast key)"
fi
exit $rc
