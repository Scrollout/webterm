#!/bin/sh
# qa:sca — known vulnerabilities in the packages the product ships (spec 003, T019,
# FR-008 to FR-015, research R5 to R7).
#
# usage: scripts/quality/sca.sh                 (lock files: backend and frontend)
#        QA_SCA_IMAGE=1 scripts/quality/sca.sh  (also builds the product image and scans it)
#
# 1. pip-audit --no-deps on gateway/requirements.lock (the shipped Python packages).
# 2. npm audit --omit=dev in frontend/ (shipped packages only).
# 2b. npm audit (dev included) in frontend/: build tools, listed apart and warn-only (FR-009a).
# 3. QA_SCA_IMAGE=1: docker build of this checkout (as dast.sh), then Trivy (pinned digest) on
#    a saved copy of the image: OS and language packages.
# 3b. Otherwise: Trivy on the published upstream image (QA_SCA_UPSTREAM_IMAGE, default
#    ghcr.io/sm26449/webterm:latest), warn only (FR-009b). QA_SCA_UPSTREAM=0 skips it.
# 4. scagate.py once over all outputs: result `sca`, .qa/sca/report.json and sca-report.html.
# A scan that fails or gets no data is "not measured" (warn), never a pass (FR-013).
# The product is tested, never changed.
# Exit: 0 pass/warn · 1 critical/high advisory with a fix · 2 malformed suppressions or result.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2
TRIVY_IMAGE=aquasec/trivy@sha256:7cced7cae583819fc7806d4cbc0dbbc7cad18b99f7d3e235192e6da8c091045c
PIP_AUDIT_VERSION=2.10.1

if [ -n "${QA_PY:-}" ]; then py=$QA_PY; elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python; else py=python3; fi
bindir=$(dirname "$py")
PATH=$bindir:$PATH
export PATH

out=$root/.qa/sca
raw=$out/scan
rm -rf "$out"
mkdir -p "$raw"
t0=$(date +%s)

# 1. backend lock file
v=$(pip-audit --version 2>/dev/null | awk '{print $2}')
if [ "$v" != "$PIP_AUDIT_VERSION" ]; then
    echo "sca: pip-audit ${v:-missing} is not the pinned $PIP_AUDIT_VERSION: backend not measured" >&2
else
    pip-audit --no-deps --disable-pip -r gateway/requirements.lock --format json \
        --output "$raw/pip.json" > "$raw/pip.log" 2>&1
    rc=$?
    if [ "$rc" -gt 1 ]; then
        echo "sca: pip-audit failed (exit $rc): backend not measured" >&2
        rm -f "$raw/pip.json"
    fi
fi

# 2. frontend lock file (shipped packages)
if command -v npm >/dev/null 2>&1; then
    cp frontend/package-lock.json "$raw/npm-lock.json"
    (cd frontend && npm audit --omit=dev --json) > "$raw/npm.json" 2> "$raw/npm.log"
    (cd frontend && npm audit --json) > "$raw/npm-all.json" 2>> "$raw/npm.log"
else
    echo "sca: npm is missing: frontend not measured" >&2
fi

# 3. product image (main, tags, weekly)
if [ "${QA_SCA_IMAGE:-0}" = "1" ]; then
    image=qa-sca-app:${GITHUB_RUN_ID:-local}
    echo "sca: building the product image from this checkout"
    if docker build -q -t "$image" --build-arg APT_REFRESH="${GITHUB_RUN_ID:-local}" . > "$raw/build.log" 2>&1 \
        && docker save -o "$raw/image.tar" "$image"; then
        docker run --rm -v "$raw:/scan" "$TRIVY_IMAGE" image --input /scan/image.tar \
            --scanners vuln --no-progress --skip-version-check --format json --output /scan/trivy.json > "$raw/trivy.log" 2>&1 \
            || { echo "sca: trivy failed: image not measured" >&2; rm -f "$raw/trivy.json"; }
        rm -f "$raw/image.tar"
    else
        echo "sca: image build failed (see .qa/sca/scan/build.log): image not measured" >&2
    fi
    docker image rm -f "$image" > /dev/null 2>&1 || true
elif [ "${QA_SCA_UPSTREAM:-1}" = "1" ] && command -v docker >/dev/null 2>&1; then
    # 3b. no build here (PRs, plain local runs): scan the published upstream image instead
    # (FR-009b). It is not this commit, so its advisories warn and never block.
    ref=${QA_SCA_UPSTREAM_IMAGE:-ghcr.io/sm26449/webterm:latest}
    echo "sca: no image built: scanning the published upstream image $ref"
    if docker run --rm -v "$raw:/scan" "$TRIVY_IMAGE" image --scanners vuln --no-progress --skip-version-check \
        --format json --output /scan/trivy.json "$ref" > "$raw/trivy.log" 2>&1; then
        echo "$ref" > "$raw/image.upstream"
    else
        echo "sca: trivy could not scan $ref: image not measured" >&2
        rm -f "$raw/trivy.json"
    fi
else
    : > "$raw/image.skip"
fi

"$py" scripts/quality/scagate.py --scan-dir "$raw" --out "$out"
gate=$?
secs=$(( $(date +%s) - t0 ))
[ "${GITHUB_ACTIONS:-}" = "true" ] || echo "SCA REPORT: $out/sca-report.html (${secs}s)"
exit "$gate"
