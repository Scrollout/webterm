#!/bin/sh
# qa:sast — source code security scan (spec 003, T011, FR-001 to FR-007, FR-016, research R1 to R4).
#
# usage: scripts/quality/sast.sh            (QA_SAST_ROOT=<dir> scans another tree, e.g. plants)
#
# 1. sastgate.py runs Bandit (gateway/app, agent/ptyd.py) and the project Semgrep rules
#    (gateway/app, agent, frontend/src) offline, in a private temp folder.
# 2. It applies sast-config.json and the reviewed sast-baseline.json from the base branch and
#    writes result `sast` and .qa/sast/report.json (counts per rule and file).
# 3. Locally only: .qa/sast/findings.json and .qa/sast/sast-report.html (lines and code).
#    With GITHUB_ACTIONS=true nothing with a line number or code is written or printed (FR-016).
# The product is tested, never changed.
# Exit: 0 pass/warn · 1 new high/medium finding · 2 tool missing, scan error or bad baseline.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2
SEMGREP_VERSION=1.189.0
BANDIT_VERSION=1.9.4

if [ -n "${QA_PY:-}" ]; then py=$QA_PY; elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python; else py=python3; fi
bindir=$(dirname "$py")
PATH=$bindir:$PATH
export PATH
for t in bandit semgrep; do
    command -v "$t" >/dev/null 2>&1 || { echo "sast: $t is missing (pip install --require-hashes -r scripts/quality/requirements.txt)" >&2; exit 2; }
done
v=$(semgrep --version 2>/dev/null | tail -1)
[ "$v" = "$SEMGREP_VERSION" ] || { echo "sast: semgrep $v is not the pinned $SEMGREP_VERSION" >&2; exit 2; }
v=$(bandit --version 2>/dev/null | head -1 | awk '{print $2}')
[ "$v" = "$BANDIT_VERSION" ] || { echo "sast: bandit $v is not the pinned $BANDIT_VERSION" >&2; exit 2; }

t0=$(date +%s)
"$py" scripts/quality/sastgate.py --scan --root "${QA_SAST_ROOT:-$root}"
gate=$?
[ "$gate" -eq 2 ] && exit 2
"$py" scripts/quality/sast_html.py || exit 2
secs=$(( $(date +%s) - t0 ))
if [ "${GITHUB_ACTIONS:-}" != "true" ] && [ -f .qa/sast/sast-report.html ]; then
    echo "SAST REPORT: $root/.qa/sast/sast-report.html (${secs}s)"
fi
exit "$gate"
