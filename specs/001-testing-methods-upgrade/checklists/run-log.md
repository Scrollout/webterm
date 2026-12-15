# Run log: US1 coverage (T018, T020)

Local runs on 2026-12-14/15. Machine: Linux (WSL2), Python 3.12.16 (uv), Node 24.22.1.
Product code is identical to `main` (`040699b2`): `git diff main HEAD -- gateway frontend agent tests` is empty.

## T018: baseline measurement

Command: `QA_ALLOW_MISSING_BASELINE=1 sh scripts/quality/cov.sh --part all`

| Figure | Line | Branch | Gated |
|--------|------|--------|-------|
| gateway | 85.49 | 77.58 | yes |
| frontend | 78.86 | 72.16 | yes |
| agent | 65.29 | 60.75 | no (CI only) |

- Suites: 180 ran, 3 failed: `agent_v54`, `host_backup_script`, `host_backup_sets`.
- The 3 failures are local only. They fail the same way without coverage:
  - `host_backup_*`: the uv Python build links `_sqlite3` into the interpreter, so the module has no `__file__`;
  - `agent_v54`: the test reads host process ids, which differ on this machine.
- Effect: the local baseline is slightly lower than a CI run would give. The gate is not stricter than CI.
  **Follow-up**: refresh `coverage-baseline.json` from the first green `qa / cov-py` run on `main`.
- Vitest: 81 files, 1431 tests passed.
- Wall time: 1514 s (25.2 min) for `--part all`. Gateway part about 24.8 min, frontend part about 13 s.

## T020: negative check (quickstart §1)

Scratch worktree at `HEAD` with the QA files copied in.
Planted change: `tests/scim_protocol_test.py` no longer calls `main()` (the suite exits 0 and tests nothing).

Command: `sh scripts/quality/cov.sh --part py` → **exit 1**.

```text
cov: gateway 84.81% line · 76.45% branch (baseline 85.49 · 77.58, tolerance 0.5)
cov: top 10 gateway/ files by drop:
   67.07%  gateway/app/scim.py  (baseline 93.36, -26.29)
   91.91%  gateway/app/ssomap.py  (baseline 93.35, -1.44)
   83.80%  gateway/app/api.py  (baseline 84.11, -0.31)
   90.20%  gateway/app/txstore.py  (baseline 90.23, -0.03)
cov: FAIL: gateway line 84.81% < baseline 85.49% − 0.5
cov: FAIL: gateway branch 76.45% < baseline 77.58% − 0.5
cov: FAIL: scripts/run-tests.sh ci exited 1
```

- The gate fails on the coverage drop and names the file that lost it (`scim.py`).
- The `tests exited 1` line comes from the 3 local-only failures above, not from the planted change.
- Wall time: 1515 s (25.2 min).

## FR-028 budget

- `cov-py` locally: about 25 min.
- First CI run (PR #9, 96ac9f0): cancelled at the 30-min limit, at suite 175 of 180.
- Second CI run (7cdcf41, `ubuntu-latest`, Python 3.12 through `setup-python`): 24m43s, inside the new 40-min limit.
  - Gateway 85.60% line · 77.82% branch, above the baseline.
  - Failed on `cert_renew_script` only: a sanity check that cannot hold under coverage. Fixed by the coverage-incompatible list (eaa85ad).
- `cov-py` runs in parallel with `docker-publish` (reference: about 32 min end to end).
- The CI time growth for SC-008 is measured on real PRs (3 before, 3 after), not here.

## T035: US2 local checks (2026-12-15)

Image: `webterm-qa:local`, built from this checkout. Rootless Docker, 8 CPUs.

| Check | Command | Result |
|---|---|---|
| Foreign target refused | `dast.sh passive --target http://example.com` and `--target=http://10.0.0.1:8000` | exit 2 both |
| Main without key | `GITHUB_REF=refs/heads/main dast.sh active` without `QA_CORPUS_KEY` | exit 2 |
| Gate self-test | `dastgate.py --self-test` | vulnerable fixture fails, clean passes, 6 bad suppression files rejected (e.g. empty reason) |
| Seal round trip | the seal step of `dast.sh` with a throwaway key | `QASEAL1`, 26 files, no `seed.json`, no ZAP work dir |
| Passive run | `dast.sh passive` | exit 0, `warn`, 238 s |
| Active run | `QA_DAST_DEADLINE=now+60min dast.sh active` | exit 1, `fail`, 2801 s (46.7 min) |

**Active run figures** (counts only):
- Authorization probes: 260, 0 high, 0 medium. WebSocket probes: 3/3 routes, 15 probes, 0 unsafe.
- ZAP: 1 pass, 12 min per account. HTTP route coverage 95.52% (≥ 90, SC-003). Shadow routes: 0.
- ZAP alerts: 6 high (one rule on 2 routes × 3 accounts), 42 medium, 3 low, 65 info.
  - The high is a false positive. An encoded slash in the token makes the route miss, so the SPA fallback answers 200 with `index.html`. No file is read.
- Contract test: 257 of 268 operations tested; 184 failures before any baseline, of which 160 are server errors.
  - Main cause: an out-of-range integer in a path or query parameter reaches SQLite and raises an overflow error (500).
- The planted-handler check of quickstart §2 is covered by these real server errors: the active run fails on them.

**Fixed during the runs:**
- ZAP expands `${VAR}` only in string fields. `dast.sh` now writes the non-secret values into the plan; the cookie stays an environment variable.
- An incomplete scan now writes a `fail` result instead of leaving an older one.
- The shadow-route metric now counts only out-of-inventory paths that answer (not 404, 405 or 401).

**Triage (maintainer decision 2026-12-15):**
- Suppressed: ZAP rule 6 on `/install/%2F…` and `/install/group/%2F…` only (false positive, reviewed by the maintainer).
- Baselined: all 184 contract findings, each with a deferred target and `review_by` 2027-03-15.
  - 157 integer overflow (product fix proposed as a separate change), 3 erasure volume (503 by design in CI), 15 negative data, 9 undeclared response content type.
- Gate rerun on the same output: `warn`, 0 high, 6 suppressed, 184 baselined, 0 new.
- First CI passive run (22efdf0): 2 findings outside the baseline, both on `GET /api/hosts/export.csv` (Owner). Reproduced locally: an overflow server error (`ids` parameter) and an undeclared `text/csv` response. Both added (186 entries).
- Watch the first active run on `main`: extend the baseline only for the overflow pattern, never for a new error type.

**Pending:** quickstart §2 through `workflow_dispatch` with `depth=active` needs `qa.yml` on `main` (after the merge).
