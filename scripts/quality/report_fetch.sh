#!/bin/sh
# Fetch the report data of the latest successful run of a workflow on main (spec 002,
# FR-007, FR-008, research R5). The QA report compares with it ("vs main"), or shows its
# overview as the "Latest weekly run" block.
#
# usage: scripts/quality/report_fetch.sh <workflow file> [report-main|report-weekly]
#        e.g. report_fetch.sh qa.yml · report_fetch.sh qa-weekly.yml report-weekly
#
# Needs GH_TOKEN (actions: read), GITHUB_REPOSITORY and GITHUB_RUN_ID; without them, or when
# no report is found, it writes a short reason and exits 0: the report says "no main report".
# Downloads only the `qa-report` artifact, into $QA_DIR/<folder>/. Prints counts only.
set -u
qa=${QA_DIR:-.qa}
wf=${1:-qa.yml}
case ${2:-report-main} in
  report-main|report-weekly) out=$qa/${2:-report-main} ;;
  *) echo "report_fetch: folder must be report-main or report-weekly" >&2; exit 2 ;;
esac
rm -rf "$out"
mkdir -p "$out"
why() { printf '%s\n' "$1" > "$out/reason"; echo "report_fetch: $wf: $1"; exit 0; }

[ -n "${GH_TOKEN:-}" ] && [ -n "${GITHUB_REPOSITORY:-}" ] || why "no GitHub context"
command -v gh >/dev/null 2>&1 || why "gh is missing"
ids=$(gh run list -R "$GITHUB_REPOSITORY" --workflow "$wf" --branch main --status success \
        --limit 10 --json databaseId -q '.[].databaseId' 2>/dev/null) || why "run list failed"
id=$(printf '%s\n' "$ids" | grep -vx "${GITHUB_RUN_ID:-0}" | grep -E '^[0-9]+$' | head -n 1)
[ -n "$id" ] || why "no successful main run"
gh run download "$id" -R "$GITHUB_REPOSITORY" -n qa-report -D "$out" >/dev/null 2>&1 \
  || why "main run has no qa-report or it expired"
[ -f "$out/report.json" ] || why "main report malformed"
# keep the data only: the main report's Markdown and HTML are not inputs
find "$out" -type f ! -name report.json -delete
echo "report_fetch: $wf: main run found"
