#!/bin/sh
# qa:sql — SQL placement, table ownership and configuration home (spec 001, T068, T071, T075,
# FR-049 to FR-056, FR-061 to FR-064, research R15, R18).
#
# usage: scripts/quality/sql.sh
#
# 1. Semgrep (pinned, local rules only, --metrics=off) on the product paths.
# 2. Cross-check (SC-011): per-file grep count of database calls versus Semgrep's sql-call sites.
# 3. sqlgate.py: labels every site, applies sql-baseline.json, writes result `sql` (blocking).
# 4. sqlowners.py: table-ownership report, result `sql-owners` (report only; exit 2 only if
#    fewer than 95% of SQL texts parse).
# The product is tested, never changed: violations go to the baselines and reports.
# Exit: 0 pass · 1 new violation · 2 environment, malformed baseline or cross-check difference.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2
SEMGREP_VERSION=1.189.0

if [ -n "${QA_PY:-}" ]; then py=$QA_PY; elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python; else py=python3; fi
bindir=$(dirname "$py")
[ -x "$bindir/semgrep" ] && PATH=$bindir:$PATH
command -v semgrep >/dev/null 2>&1 || { echo "sql: semgrep is missing (pip install --require-hashes -r scripts/quality/requirements.txt)" >&2; exit 2; }
v=$(semgrep --version 2>/dev/null | tail -1)
[ "$v" = "$SEMGREP_VERSION" ] || { echo "sql: semgrep $v is not the pinned $SEMGREP_VERSION" >&2; exit 2; }

out=$root/.qa/sql
rm -rf "$out"
mkdir -p "$out"
t0=$(date +%s)
paths="gateway agent frontend/src scripts deploy $(find . -maxdepth 1 -name '*.sh' | sort | tr '\n' ' ')"
# shellcheck disable=SC2086
semgrep scan --metrics=off --disable-version-check --quiet \
    --config scripts/quality/semgrep/sql.yml --json \
    --exclude tests --exclude docs --exclude scripts/quality \
    $paths > "$out/semgrep.json" 2> "$out/semgrep.err"
rc=$?
if [ "$rc" -ne 0 ] && [ "$rc" -ne 1 ]; then
    echo "sql: semgrep failed (exit $rc)" >&2
    exit 2
fi

# grep side of the cross-check: database calls with an argument, comment lines skipped
# shellcheck disable=SC2086
find gateway agent scripts deploy -name '*.py' -not -path '*/tests/*' -not -path 'scripts/quality/*' \
    -not -path '*/node_modules/*' 2>/dev/null | sort | while read -r f; do
    n=$(grep -E '\.(execute|executemany|executescript|execute_fetchall|fetchone|fetchall|execute_returning|execute_returning_all)\(\s*($|[^)[:space:]])' "$f" \
        | grep -cvE '^\s*#')
    [ "$n" -gt 0 ] && printf '%s\t%s\n' "$f" "$n"
done > "$out/grep-calls.tsv"

secs=$(( $(date +%s) - t0 ))
"$py" scripts/quality/sqlgate.py --semgrep "$out/semgrep.json" --crosscheck "$out/grep-calls.tsv" --seconds "$secs"
gate=$?

owners=0
if [ -f scripts/quality/sqlowners.py ]; then
    "$py" scripts/quality/sqlowners.py --semgrep "$out/semgrep.json"
    owners=$?
fi
[ "$gate" -ne 0 ] && exit "$gate"
[ "$owners" -eq 2 ] && exit 2
exit 0
