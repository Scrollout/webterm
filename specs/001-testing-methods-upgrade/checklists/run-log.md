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

- `cov-py` locally: about 25 min, inside its 30-min `timeout-minutes`.
- `cov-py` runs in parallel with `docker-publish` (reference: about 32 min end to end), so it ends before it.
- **Risk**: the GitHub runner may be slower than this machine. If the first CI run of `cov-py` exceeds about 28 min: split the suite, or raise the job budget through a spec change.
- The CI time growth for SC-008 is measured on real PRs (3 before, 3 after), not here.
