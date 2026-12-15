#!/bin/sh
# qa:config — configuration home check (spec 001, T075, FR-061 to FR-064, research R18).
#
# usage: scripts/quality/config.sh
#
# confgate.py runs ruff TID251 (scripts/quality/ruff-config.toml, QA-only) on gateway/app,
# matches each environment read outside gateway/app/config.py against config-baseline.json,
# and checks that every variable config.py reads is documented. Result `config` (blocking).
# The product is tested, never changed: existing reads go to the baseline and deferred targets.
# Exit: 0 pass · 1 new read or undocumented variable · 2 environment or malformed fixture.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2
RUFF_VERSION=0.17.7

if [ -n "${QA_PY:-}" ]; then py=$QA_PY; elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python; else py=python3; fi
bindir=$(dirname "$py")
[ -x "$bindir/ruff" ] && PATH=$bindir:$PATH
command -v ruff >/dev/null 2>&1 || { echo "config: ruff is missing (pip install --require-hashes -r scripts/quality/requirements.txt)" >&2; exit 2; }
v=$(ruff --version 2>/dev/null | awk '{print $2}')
[ "$v" = "$RUFF_VERSION" ] || { echo "config: ruff $v is not the pinned $RUFF_VERSION" >&2; exit 2; }

exec "$py" scripts/quality/confgate.py --ruff "$(command -v ruff)"
