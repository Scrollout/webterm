#!/bin/sh
# qa:report — build the public-safe QA report from .qa/ (spec 002, FR-004, FR-010, FR-016).
#
# usage: scripts/quality/report.sh [--workflow qa|qa-weekly] [--out DIR]
#
# 1. report.py: reads the results and detail files in $QA_DIR (default .qa), refuses any
#    value outside the allowlist, writes report.json, report.md, report.html and comment.md.
# 2. report_check.py: the leak check on synthetic inputs (planted values must not reach output).
# Logs print paths, sizes and counts only (FR-017). Standard library only (FR-019).
# Exit: 0 built and leak check clean · 1 refused value or leak · 2 environment.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2
py=${QA_PY:-python3}
command -v "$py" >/dev/null 2>&1 || { echo "report: python3 is missing" >&2; exit 2; }

qa=${QA_DIR:-.qa}
"$py" "$here/report.py" --dir "$qa" "$@" || exit $?
"$py" "$here/report_check.py" || { echo "report: leak check failed" >&2; exit 1; }
case " $* " in *" --self-test "*|*" --cross-check "*) exit 0 ;; esac
out=$qa/report
echo
echo "FINDINGS REPORT: $root/$out/findings.html  (Markdown: $out/findings.md)"
sed -n '/^## 1. Summary/,/^## 2. /p' "$out/findings.md" | sed '$d'
