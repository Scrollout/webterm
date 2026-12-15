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

## T049: US3 local checks (2026-12-15)

Interpreter: `.venv` Python 3.12, Hypothesis 6.173.3 (the QA pin).

| Check | Result |
|---|---|
| `prop.sh` twice on the same tree | identical: 7 targets, 40 properties, 16 074 cases, about 25 s each |
| Planted false property (`n < 1000`) | `prop` fails with 1 new finding; shrunk input `n=1000` only in `.qa/prop/`; nothing in the CI-mode console |
| Orphan suite (exits 3) | `prop` fails: "did not run" |
| `fuzz.sh --minutes 1`, twice, throwaway key | 33 runs, 755 578 cases, 0 new crashes, 412 s and 410 s; corpus sealed, no plaintext left |
| Corpus store and replay | planted failure stored (19 files); the next run replays it in 2 cases instead of 53 |
| `advisory.py` | self-test ok; no tokens → exit 2; dry run sends the 3 advisory fields and a generic issue; live read-only audit: 0 closed issues |

**Findings** (recorded in `tests/fixtures/quality/prop-findings.json`, not fixed):
- CSV hosts: a non-ASCII digit in the port (e.g. `²`) passes `isdigit()`, then `int()` raises; the import route answers 500. 2 properties.
- Command guard: the default rules miss 5 shell rewrites of a flagged command: a quoted word, a backslash in a word, a line continuation, `${IFS}` for spaces, long `rm` flag spellings. Whitespace variants are caught. The guard is documented as a safety net, not access control.

**Fixed in the harness during the checks:**
- A forced Hypothesis seed turned the example database off; the fuzz seed now seeds Hypothesis's own generator.
- A suite with an open database thread did not exit; the harness now exits hard after writing its report.
- Test bugs (not product findings): `ApiError.status_code`, and a same-type field value counted as "broken" in the MQTT property.

**Pending (needs `main` and secrets):** the manual `qa-weekly` run with a planted crash, one private advisory draft and one generic issue, then their deletion.

## US4: mutation testing, local runs (2026-12-15)

Cosmic Ray 8.9.0, `.venv` Python 3.12, HEAD fa4b842. All mutation in temporary worktrees; `git status` clean after every run.

| Module | Mutants (slice) | Run | Killed | Survived | Not reached | Score |
|---|---|---|---|---|---|---|
| `signing.py` | 152 | full, 4 sessions, 35 s | 136 | 16 | 0 | **89.47%** |
| `stepup.py` | 284 | full, 4 sessions | 152 | 132 | 0 | **53.52%** |
| `shares.py` | 330 | full, 4 sessions | 132 | 198 | 0 | **40.00%** |
| `authz.py` | 1082 (slice 2 of 2) | sample, 8 sessions, 20 min, 120 s timeout | 92 | 105 | 885 | 46.7% (sample) |

stepup, shares and signing together took 50 min with 4 sessions.

**Survivors by function (findings, not fixed):**
- `shares.py`: `revoke_all_shares` 120, `delete_replay_links` 48, `revoke_replay_links` 13.
- `stepup.py`: `consume_factor` 33, `background_stepup_at` 28, `require_account_reauth` 23, `reauth_for_access_change` 14.
- `signing.py`: `import_key` 5, `generate` 4, `is_encrypted` 3, `substitute_pubkey` 3.

**Checks:**
- A sequential run and a 4-shard run of `signing.py` give identical survivors (16) and score.
- 4 shards of the `authz.py` slice: 274 + 261 + 296 + 251 = 1082, no overlap.
- Stop signal during a 4-session run: exit 143 in 1 s; no Cosmic Ray process, worktree or temp directory left.
- Synthetic gate data: an equivalent is dropped; a deferred survivor leaves the SC-006 denominator (80.0% raw → 88.89%); a drop opens one `qa:mutation` issue with file, line and operator only, no diff.

**Timing:** `authz.py` at 120 s: 50 of 198 test runs hung until the timeout. At 30 s: no hang, throughput up 40% (13.8 runs per minute with 8 sessions). Projected full slice: about 80 min locally (8 sessions), about 110 min on CI (4 sessions), within the 210-min budget.

**Pending:** T055, the baseline and triage, after the first weekly run on `main`.

## T063: US5 formal models, quickstart §5 (2026-12-15)

TLC 1.7.4 (`tla2tools.jar` SHA-256 verified), Temurin 21.0.13.1 JRE (Adoptium checksum verified), 8 workers.

| Model | MC.cfg: distinct states, depth, s | Broken.cfg: invariant, trace | MC-deep.cfg: distinct states, s |
|---|---|---|---|
| `fencing` | 24, 3, 1 | `OneServer`, 4 steps | 110, 1 |
| `session` | 18, 4, 1 | `OneOwner`, 3 steps | 576, 2 |
| `shares` | 57, 10, 1 | `NoAccessAfterRevoke`, 6 steps | 849, 0 |
| `stepup` | 4356, 18, 1 | `NoActWithoutValidStepUp`, 6 steps | 1 404 928, 19 |
| `supersede` | 74, 7, 0 | `NoInputToSuperseded`, 5 steps | 3452, 1 |

`formal.sh`: 5/5 hold, 5/5 bugs caught, 9 s in all. `--deep`: 27 s in all.

**Negative checks:**
- Planted model whose bug changes nothing: "Broken missed", `formal` fails.
- Syntax error in a planted model: "MC fail", `formal` fails.
- Wrong pinned SHA-256: "checksum mismatch; refusing to run it", exit 2.
- Tampered cached jar: deleted, downloaded again, verified, run passes.

**Design finding (recorded, not fixed):** `fencing/Finding.cfg`, a 6-step counterexample.
1. g1 boots and holds the flock on `.lock`.
2. DATA_DIR becomes writable by others while g1 runs.
3. A third party replaces `.lock`.
4. The mode is fixed again.
5. g2 boots on the new file. Two gateways serve one volume.

The boot-time owner and mode check does not cover a change after boot. Entry: `deferred-targets.json`, target "fencing: lock name trusted after boot".

## T078: US6 SQL placement and configuration home, quickstart §5a (2026-12-15)

Semgrep 1.189.0, sqlglot 30.40.0, ruff 0.17.7.

**`task qa:sql`: exit 0, 20 s (SC-011: ≤ 2 min).**

| Count | Value |
|---|---|
| Sites | 2473 |
| In home | 2362 |
| Outside home | 0 new · 24 baselined |
| Formatted | 0 new · 87 baselined |
| Stale | 0 |
| Cross-check differences | 0 (1043 calls, grep = Semgrep in every file) |

- The 24 outside-home sites read or write `connection_type` outside `conntypes.py` (21), plus `remove.sh` and `upgrade.sh` (3).
- The 87 formatted sites were reviewed one by one. Each builds SQL text from fixed parts only: `?` placeholder lists, module constants, fixed column maps or schema names. All values are bound with `?`.
- Defects (a value reaches SQL text): 0.
- The R15 trial expected 15 formatted sites. The final rule also catches `%` and `+` joins, so the count is 87.
- `scripts/backup.sh` uses the SQLite backup API through ctypes. It holds no SQL text, so it needs no entry.

**Ownership report (same task): `warn`, exit 0.**
- 44 tables, 44 owned, 0 unowned, 189 foreign writes.
- 35 of 1048 SQL texts unparsed (96.7% parsed; SC-012: ≥ 95%). Each is a fragment joined with `+`.
- Most foreign writes: `hosts` 28, `sessions` 23, `users` 22, `app_settings` 16, `role_bindings` 15.
- Deferred target: "ownership gate".
- **To a maintainer:** 23 owners are marked "proposed, needs review": agent_events, api_tokens, app_settings, command_history, connections, deleted_accounts, email_challenges, enroll_groups, hosts, mqtt_broker, mqtt_handoff, oidc_group_roles, pending_ssh_keys, push_subscriptions, recovery_codes, seen_logins, sessions, snippets, split_views, tx_quarantine, tx_state, users, web_sessions.

**`task qa:config`: exit 0, 0.2 s (SC-014: ≤ 30 s).**
- 13 environment reads outside `config.py`, in 8 files. All are baselined, each with a Deferred target.
- 49 variables. 27 lack documentation: 21 are missing only from the example files, 5 only from `docs/CONFIGURATION.md`, and `WEBTERM_DATA_DIR` from both. Each has an exemption with a reason.
- Deferred targets: "config docs" (6 variables missing from `CONFIGURATION.md`) and "constitution exception list" (`api.py` is not a reader; 6 readers are not named).

**Negative checks:**
- `sqlgate.py --self-test`: outside → exit 1 (3 violations), formatted → exit 1, clean → exit 0. No `sql-text` site in the decoy file.
- `confgate.py --self-test`: outside, alias and undoc → exit 1; clean → exit 0. The install-script text is not reported.
- First PR against `main` (`GITHUB_BASE_REF=main`): every new fixture falls back to the PR copy with a warning; all gates pass.


## T081: scope guard and design rules (2026-12-15)

Base: `aa9db21` (main before PR #9). Head: `1f4d98a` (main after PR #12), plus the Polish files.

- **Scope guard (SC-009), quickstart §0:** empty output. No product path changed in PR #9 to #12.
- **Changed files that are not new, outside `specs/`:** 2 Spec Kit governance files only.
  - `.specify/memory/constitution.md`: amendment v1.1.0, a prerequisite in the quickstart.
  - `.specify/extensions/git/git-config.yml`: the auto-commit hook setting.
- **FR-003:** built the image from this tree. No path under `scripts/quality/`, `tests/prop/`, `tests/formal/` or `tests/fixtures/quality/`, and no `Taskfile.yml`, is in it. `pip list` in the image shows none of semgrep, sqlglot, ruff, hypothesis, cosmic-ray, schemathesis or coverage. `.dockerignore` already drops `tests` and `docs`.
- **FR-030:** `scripts/check-doc-counts.sh` passes (180 suites in `CONTRIBUTING.md`, 234 e2e checks in `README.md`). The count comes from `CI_TESTS` in `scripts/run-tests.sh`, which this feature does not change. The `tests/prop/` suites run through `prop.sh`.
- **FR-041:** outbound hosts in `.github/workflows/qa*.yml` and `scripts/quality/`: `github.com`, `api.github.com`, the ZAP image on `ghcr.io` (by digest), and `http://app` on the internal `qa-dast` network. `example.com`, `ci.invalid` and `evil.invalid` appear only as planted test data in self-tests. Package downloads go to PyPI and npm through pinned, hashed requirements.


## T082: local run and PR timing (2026-12-15)

- **Local `task qa`:** 3 suite failures, all environment-only (no live host, no Java for TLC on this machine). No gate failed on product code.
- **CI timing:** `qa` median 33.5 min after this feature, against 32 min before. Within the budgets (`cov-py` ≤ 40 min, PR `dast` ≤ 15 min).

## T083: manual runs on `main` (2026-12-15), partial

Manual `qa` (run 49568853256, `depth=active`, `gate=true`):

| Job | Result | Time |
|---|---|---|
| Backend coverage | pass | 24 min |
| Frontend coverage, property tests, formal, SQL and config | pass | ≤ 1.2 min each |
| Live app security scan (active) | **fail** | 42 min |
| Release gate | **fail** (follows DAST) | 7 s |

- DAST counts: 1 high, 18 medium, 3 low alerts. 1 new API contract failure that returns a server error (500). Authorization probes: 260, 0 high. Route coverage 95.5 %, WebSocket 100 %.
- 2 API contract baseline entries no longer fail: remove them from `api-contract-baseline.json`.
- Detail is sealed (`security-scan` artifact). Unseal with `QA_CORPUS_KEY` to name the alert and route.
- The gate failed as designed: SC for the release gate holds (a high DAST finding blocks a release).

Manual `qa-weekly` (run 49568845880):

- Formal deep: pass. Fuzz triage audit: pass.
- Dependency scan: fail. 6 advisories in `mcp` and `wcmatch`, both pinned by Semgrep. Triage and reviewed suppression: spec 002 T032 (PR #13).
- Fuzzing and mutation: still running at the time of writing (budgets 240 and 340 min).

T083 stays open until the weekly run ends and the high DAST alert is triaged.
