#!/bin/sh
# qa:mut — mutation testing with Cosmic Ray (spec 001, T052, T084-T086, FR-019 to FR-022, FR-047, research R6).
#
# usage: scripts/quality/mut.sh [module ...]     (default: every module in mut-modules.json)
#   e.g. scripts/quality/mut.sh gateway/app/authz.py
#
# All mutation happens in temporary `git worktree`s of HEAD under $RUNNER_TEMP (or mktemp),
# removed by a trap on every exit. The main checkout is never touched (FR-021), so
# `git status` stays clean. Uncommitted changes are not mutated: commit first.
#
# Parallel shards (research R6): QA_MUT_WORKERS sessions (default: CPU count, at most 4),
# each in its own worktree with Cosmic Ray's `local` distributor. `mutgate.py prep --shard i/N`
# gives each a disjoint part of this week's slice. The `http` distributor is never used:
# its worker binds every interface without authentication and runs any command it gets.
#
# Per module: the suites must pass unmutated; then per shard `init`, `mutgate.py prep`,
# `exec` inside the module's time budget and `mutgate.py dump`; the shard outputs are
# concatenated to .qa/mut/<module>.jsonl. `mutgate.py gate` writes result `mut`.
# The product is tested, never changed: survivors are findings in .qa/mut/report.json.
# Local sample: QA_MUT_WORKERS=8 QA_MUT_MINUTES=20 scripts/quality/mut.sh gateway/app/authz.py
# Exit: 0 done (a drop is `warn`, FR-027) · 2 environment missing · 143 stopped.
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root" || exit 2

if [ -n "${QA_PY:-}" ]; then py=$QA_PY
elif [ -x .venv/bin/python ]; then py=$root/.venv/bin/python
else py=python3
fi
"$py" -c "import cosmic_ray" 2>/dev/null || {
    echo "mut: Cosmic Ray is missing. Run: $py -m pip install --require-hashes -r scripts/quality/requirements.txt" >&2
    exit 2; }
QA_T0=${QA_T0:-$(date +%s)}
export QA_T0

workers=${QA_MUT_WORKERS:-$(nproc 2>/dev/null || echo 1)}
case $workers in ''|*[!0-9]*) workers=1 ;; esac
[ "$workers" -lt 1 ] && workers=1
[ -z "${QA_MUT_WORKERS:-}" ] && [ "$workers" -gt 4 ] && workers=4

# per-suite timeout: the slowest mapped suite takes 7.9 s unmutated (2026-12-15); a hanging
# mutant is killed at this limit. The unmutated check below uses the same limit, so a slow
# runner shows "module not run" instead of false kills.
suite_timeout=${QA_MUT_SUITE_TIMEOUT:-30}
case $suite_timeout in ''|*[!0-9]*) suite_timeout=30 ;; esac

out=$root/.qa/mut
rm -rf "$out"
mkdir -p "$out"
tmp=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/qa-mut.XXXXXX") || exit 2
pids=

killtree() {
    # children first, so no process is re-parented and missed (Cosmic Ray starts
    # each test command in a new session, but it stays a child of its exec)
    for c in $(pgrep -P "$1" 2>/dev/null); do killtree "$c"; done
    kill -TERM "$1" 2>/dev/null
}
cleanup() {
    for p in $pids; do killtree "$p"; done
    i=1
    while [ "$i" -le "$workers" ]; do
        git -C "$root" worktree remove --force "$tmp/wt$i" >/dev/null 2>&1
        i=$((i + 1))
    done
    git -C "$root" worktree prune >/dev/null 2>&1
    rm -rf "$tmp"
}
stop() {
    trap - INT TERM
    echo "mut: stopped" >&2
    exit 143          # the EXIT trap stops every session tree, then removes the worktrees
}
trap cleanup EXIT
trap stop INT TERM

i=1
while [ "$i" -le "$workers" ]; do
    git worktree add -q --detach "$tmp/wt$i" HEAD || { echo "mut: git worktree add failed" >&2; exit 2; }
    i=$((i + 1))
done
echo "mut: $workers parallel session(s)"

if [ "$#" -gt 0 ]; then mods=$*
else mods=$("$py" -c "import json;print(' '.join(json.load(open('scripts/quality/mut-modules.json'))['modules']))")
fi

for m in $mods; do
    s=$(printf %s "$m" | tr -c 'a-z0-9\n' '-' | sed 's/^-*//;s/-*$//')
    spec=$("$py" - "$m" <<'EOF'
import json, sys
mods = json.load(open("scripts/quality/mut-modules.json"))["modules"]
c = mods.get(sys.argv[1])
if not c:
    sys.exit(1)
print(c["minutes"], " ".join(["tests/%s_test.py" % t for t in c["suites"]] +
                             ["tests/prop/%s_prop.py" % p for p in c.get("props", [])]))
EOF
) || { echo "mut: $m is not in mut-modules.json" >&2; continue; }
    minutes=${spec%% *}
    # QA_MUT_MINUTES caps the budget for a local sample run; mutants not reached are reported as such
    if [ -n "${QA_MUT_MINUTES:-}" ] && [ "$QA_MUT_MINUTES" -lt "$minutes" ] 2>/dev/null; then minutes=$QA_MUT_MINUTES; fi
    tests=${spec#* }
    # the test command runs in the session's worktree (its working directory): each suite
    # with $suite_timeout s timeout and a fresh data directory (FR-047), fastest first, stopping at the
    # first failure (a killed mutant)
    {
        echo '#!/bin/sh'
        echo "t0=\$(date +%s); trap 'echo \$(( \$(date +%s) - t0 )) >> \"$tmp/$s.times\"' EXIT"
        for t in $tests; do
            echo "d=\$(mktemp -d); WEBTERM_DATA_DIR=\$d QA_PROFILE=ci timeout $suite_timeout '$py' -W ignore $t >/dev/null 2>&1; rc=\$?; rm -rf \"\$d\"; [ \$rc -eq 0 ] || exit 1"
        done
        echo 'exit 0'
    } > "$tmp/run-$s.sh"
    cat > "$tmp/$s.toml" <<EOF
[cosmic-ray]
module-path = "$m"
timeout = 300.0
excluded-modules = []
test-command = "sh $tmp/run-$s.sh"

[cosmic-ray.distributor]
name = "local"
EOF
    echo "mut: $m (budget $minutes min, $workers shard(s))"
    if ! (cd "$tmp/wt1" && sh "$tmp/run-$s.sh"); then
        echo "mut: $m: the suites fail without mutation; module not run"
        continue
    fi
    pids=
    i=1
    while [ "$i" -le "$workers" ]; do
        (
            cd "$tmp/wt$i" || exit 2
            db=$tmp/$s-$i.sqlite
            "$py" -m cosmic_ray.cli init "$tmp/$s.toml" "$db" > "$tmp/$s-$i.log" 2>&1 || exit 0
            "$py" "$root/scripts/quality/mutgate.py" prep "$m" "$db" --shard "$i/$workers"
            timeout $((minutes * 60)) "$py" -m cosmic_ray.cli exec "$tmp/$s.toml" "$db" >> "$tmp/$s-$i.log" 2>&1
            [ $? -eq 124 ] && echo "mut: $m: shard $i: time budget reached; the rest is reported as not run"
            "$py" "$root/scripts/quality/mutgate.py" dump "$m" "$db" "$tmp/$s-$i.jsonl"
            # mutation must never leak into the worktree's next module
            git checkout -q -- . 2>/dev/null
        ) &
        pids="$pids $!"
        i=$((i + 1))
    done
    for p in $pids; do wait "$p"; done
    pids=
    cat "$tmp/$s"-*.jsonl > "$out/$s.jsonl" 2>/dev/null
    if [ -s "$tmp/$s.times" ]; then
        sort -n "$tmp/$s.times" | awk -v m="$m" '{a[NR]=$1; t+=$1; if ($1>=100) slow++}
            END {printf "mut: %s: %d test runs · median %ds · p90 %ds · max %ds · %d at 100 s or more · %d s in all\n",
                 m, NR, a[int((NR+1)/2)], a[int(NR*0.9)+(NR*0.9>int(NR*0.9))], a[NR], slow, t}'
    fi
done

"$py" scripts/quality/mutgate.py gate
