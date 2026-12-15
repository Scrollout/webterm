# Research: Testing Methods Upgrade

**Feature**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-12-14

User input for this plan:

- Do not change existing code.
- Use new CI workflows with concise names.
- Produce summary reports.
- Consider whether a Taskfile is feasible.

## Repository facts the design depends on

| Fact | Source | Consequence |
|------|--------|-------------|
| Backend tests are plain scripts (`python tests/x_test.py`), not pytest. | `scripts/run-tests.sh` | Tools that need pytest (mutmut 3, pytest-cov) do not fit. The tools must accept an arbitrary command. |
| `run-tests.sh` takes the interpreter from `$PY`. It calls `"$PY" -` (stdin) for its preflight and `"$PY" tests/<t>_test.py` for each suite. | `scripts/run-tests.sh` | A wrapper passed as `PY` can add coverage with no edit to the runner. |
| The runner fails on any `tests/*_test.py` that no list names (`check_orphans`). | `scripts/run-tests.sh` | New test files named `tests/*_test.py` force an edit to the runner. New suites need another name or location. |
| `check-doc-counts.sh` compares the `CI_TESTS` count with `CONTRIBUTING.md`. | `scripts/check-doc-counts.sh` | Adding to `CI_TESTS` forces a doc edit. Keeping new suites out of `CI_TESTS` avoids that. |
| CI uses Python 3.12 (runner) and Node 24, and pins actions by SHA on `ubuntu-24.04`. | `docker-publish.yml` | New workflows use the same versions and the same pinning rules. |
| The app disables OpenAPI (`openapi_url=None`). | `gateway/app/main.py:387` | DAST can't fetch a spec from the running app. A script generates it offline with `app.openapi()`, with no code change. |
| `scripts/route-matrix.py` prints every route the code declares. | `scripts/route-matrix.py` | Gives the denominator for DAST route coverage (SC-003). |
| CI boots the image with `WEBTERM_SETUP_TOKEN=ci-e2e-token`. | `docker-publish.yml` smoke step | DAST seeding reuses that boot recipe. |
| Automation tokens can't pass step-up. | `docs/AUTOMATION-TOKENS.md` | DAST authenticates as a browser would: password, TOTP, then a step-up grant. |
| Built-in roles: Owner, Admin, Operator, Viewer. | `docs/ROLES.md` | Admin pass uses the Owner created at setup. The low-privilege pass uses Viewer. |
| Public repo: artifacts and job logs are readable by anyone. Caches can be restored by fork PRs. | GitHub platform | Fuzz crash inputs and DAST details must not reach logs, artifacts or plaintext caches (FR-013, FR-017). |
| `docker-publish.yml` publishes the image on `main` and `v*` without depending on other workflows. | `docker-publish.yml` | A new workflow can't stop publishing on its own. See decision R11. |

## Decisions

### R1 Coverage measurement (Python)

- **Decision**: coverage.py, pinned exact (≥ 7.10 for `[run] patch = subprocess`).
  - A wrapper `scripts/quality/pycov` is passed as `PY` to the unchanged `run-tests.sh ci`.
  - For `-` or non-file arguments, the wrapper runs plain `python3`.
  - Otherwise it runs `python3 -m coverage run --parallel-mode --rcfile=scripts/quality/coveragerc`.
  - `patch = subprocess` covers the uvicorn child process that `security_test` starts.
  - Branch coverage is on.
  - Reports are split by `--include`: `gateway/app/*` is the gated figure; `agent/*` is reported only (FR-004a).
- **Rationale**: no edit to the runner, the tests or the app. One measurement covers all ~190 hermetic suites.
- **Alternatives considered**:
  - pytest-cov: needs pytest.
  - `sitecustomize` hook only: misses the wrapper-free path and is fragile.
  - Editing `run-tests.sh`: forbidden by user input.

### R2 Coverage measurement (frontend)

- **Decision**: `@vitest/coverage-v8`, pinned to the exact installed `vitest` version.
  - CI installs it with `npm i --no-save --ignore-scripts` after `npm ci`.
  - It runs with CLI flags (`vitest run --coverage.enabled --coverage.provider=v8 --coverage.reporter=json-summary`).
  - **Integrity** (FR-040): `scripts/quality/npm-pins.json` holds the expected `sha512` integrity.
    After install, `cov.sh` compares it with the `integrity` that npm recorded in `node_modules/.package-lock.json`, and fails on any mismatch.
    This gives the same guarantee as a lockfile entry.
- **Rationale**: no edit to `package.json`, the lockfile or the Vitest config. A version or integrity mismatch fails the job.
- **Alternatives considered**:
  - Adding a devDependency: edits an existing file.
  - istanbul provider: slower, and no benefit here.

### R3 Coverage baseline and gate

- **Decision**: `tests/fixtures/quality/coverage-baseline.json` holds the line and branch percentages for `gateway` and `frontend`.
  - `scripts/quality/covgate.py` fails when a figure drops by more than 0.5 points (FR-007).
  - It lists the files with the largest drops.
  - Raising the baseline means editing the JSON in a reviewed PR (FR-008).
  - Files run only by the `local`, `stack` or `root` groups are labelled "not measured in CI".
- **Rationale**: a figure in the repo is the simplest reviewed baseline and needs no external service.
- **Alternatives considered**: Codecov or Coveralls: third-party service, a token, and the data leaves GitHub.

### R4 Property-based tests (per change)

- **Decision**: Hypothesis, pinned exact.
  - Suites live in `tests/prop/<topic>_prop.py`, outside the `tests/*_test.py` glob, so `run-tests.sh` is untouched.
  - The runner is `scripts/quality/prop.sh`.
  - The `ci` profile uses `derandomize=True`, `max_examples=500`, `deadline=None` and a 420 s suite timeout (FR-015).
  - Each found failure becomes an `@example(...)` regression case in the same file (FR-018).
  - Targets are reached only through existing functions (FR-001):

  | FR-014 target | Entry point used (existing) |
  |---------------|-----------------------------|
  | Path and file-name validation | `fscopy.check_path`, `fserrors.show_path` |
  | Forward target and host validation | `netnames.valid_host`, `netnames.parse_ip`, `netnames.target_refused`, `fwddomain` |
  | Agent protocol frame decoding | Existing parse functions in `agent/ptyd.py`, imported as tests already do |
  | MQTT payload validation | `mqtthold.valid_mqtt_id`, `mqttlink.validate_*`, the `v1` schema `docs/design/evershell-mqtt-v1.schema.json` |
  | CSV host import, including formula injection on export | The import route, via the in-process ASGI client used by `hosts_csv_test`; `api._csv_port`, `api._csv_bool` and `api._csv_cell` (all in `hosts_csv_prop.py`) |
  | Guardrail rule matching | `cmdguard` public functions |
  | Terminal escape-sequence parsing | `osc133.Osc133Scanner.feed` (and `txformat` record decoding) |

  - A target with no reachable entry point is logged as a deferred finding (FR-001).
- **Rationale**: Hypothesis works with plain scripts (`@given` on a function called from `__main__`), shrinks failures to minimal inputs, and needs no compiler toolchain.
- **Alternatives considered**: registering in `CI_TESTS`: edits `run-tests.sh` and `CONTRIBUTING.md`, and needs Hypothesis in `requirements-dev.txt`.

### R5 Fuzzing (scheduled)

- **Decision**: the same Hypothesis suites run under a `fuzz` profile.
  - Random seeds and a time box of at least 30 minutes per handler (SC-005).
  - Corpus: Hypothesis `DirectoryBasedExampleDatabase`, kept in the Actions cache only after encryption.
  - Encryption uses AES-GCM through `cryptography`, already a gateway dependency, with the `QA_CORPUS_KEY` secret. Fork PRs don't get the secret, so they can't read a restored cache.
  - Key handling (FR-038):
    - `seal.py` derives separate keys with HKDF-SHA256, labels `qa-corpus` and `qa-dast`;
    - each seal uses a random 96-bit nonce;
    - each file starts with a header of magic, key id (first 8 hex chars of the key's SHA-256) and nonce.
    - The cache key includes the key id, so a rotation starts a fresh corpus.
  - Runs use a fresh `mktemp` data directory (FR-047). Only the final `report` step gets `QA_ADVISORY_TOKEN`.
  - Failure output is captured, never printed:
    - the job log shows only `crash found, triage pending` (FR-017);
    - the reproducing input goes to a private repository security advisory draft, created with the `QA_ADVISORY_TOKEN` secret (a fine-grained token with *Repository security advisories: write*; `GITHUB_TOKEN` can't create advisories);
    - a public issue with label `qa:fuzz-triage` is the public signal. Its title is `fuzz: crash found, triage pending (#<opaque id>)`, with no handler name (FR-045).
- **Rationale**: one framework for property and fuzz runs. Pure Python fits the agent's Python 3.6 code and the 3.12 gateway.
- **Alternatives considered**:
  - Atheris (coverage-guided libFuzzer): stronger at exploring inputs, but adds a native toolchain and has lagged on new Python versions. Keep it as a later upgrade.
  - HypoFuzz: AGPL licence.
  - OSS-Fuzz: needs an application and a public crash tracker.

### R6 Mutation testing

- **Decision**: Cosmic Ray, pinned exact. It accepts any test command.
  - Each run happens in a temporary `git worktree` under `$RUNNER_TEMP`, never in the checkout (FR-021).
  - Each target module maps to the suites that exercise it:

  | Module | Test command (existing suites) |
  |--------|-------------------------------|
  | `gateway/app/authz.py` | `route_auth`, `rbac_matrix`, `rbac_escalation`, `rbac_filter` |
  | `gateway/app/stepup.py` | `stepup`, `sec_stepup_hardening`, `sec_stepup_cap`, `sec_stepup_factor` |
  | `gateway/app/signing.py` (agent update signatures) | `signing`, `agent_update_signing`, `signing_api` |
  | `gateway/app/shares.py` (share scope) | `share_scope`, `share_ratelimit`, `share_presence` |

  - Equivalent mutants: `tests/fixtures/quality/mutation-equivalents.json`, keyed by file, operator and a hash of the mutated source line, so line moves don't reopen them (FR-022).
  - A score below the per-module baseline opens or updates one public issue per module, with label `qa:mutation` (FR-020). The issue lists file, line and operator, with no diff.
  - The worktree is removed in a `trap` on exit, even on failure. Runs use a fresh temporary data directory (FR-047).
  - **Parallel shards** (added 2026-12-15, measured): `authz.py` has 2212 mutants at about 40 s each, so one sequential session covers about 30% of a slice in 210 min.
    `mut.sh` runs `QA_MUT_WORKERS` independent Cosmic Ray sessions (default: CPU count, at most 4), each in its own worktree with the `local` distributor.
    Each session takes a disjoint shard of the slice: a stable hash of operator, source line and occurrence, modulo the worker count.
    The mapped suites run in-process through ASGI and open no port, so shards don't collide. Each test run has its own data directory.
- **Rejected for parallelism**: Cosmic Ray's `http` distributor. Its `http-worker` binds every interface with no authentication and runs any `test_command` it receives. That is remote code execution on the local network.
- **Rationale**: mutmut 3 and mutpy need pytest or are unmaintained. Cosmic Ray runs any command, which matches plain scripts.
- **Alternatives considered**: mutmut 2 (old, Python version limits); writing our own mutator (unjustified).

### R7 DAST

- **Decision**: OWASP ZAP, run as the official container pinned by digest, driven by the Automation Framework plans `scripts/quality/zap/{passive,active}.yaml`.
  - **Target**: the image under test, built in the workflow with the shared `type=gha` cache and booted with the CI smoke recipe on `127.0.0.1`. Every plan sets `context.urls` to that host only, and the job fails on any other host (FR-012).
  - **Spec input**: `scripts/quality/openapi.py` writes `app.openapi()` to a file, without serving it.
  - **Seeding**: `scripts/quality/dast_seed.py` uses the setup token to create the Owner (admin pass), sets TOTP with a known test secret, and creates a Viewer with TOTP.
  - **Auth**:
    - the seed script logs both accounts in and obtains a step-up grant for each;
    - session cookies are passed to ZAP through the replacer;
    - the active scan runs once per account in time-boxed passes shorter than the step-up lifetime, which is read from config at run time, and each pass re-mints its grant.
  - **Isolation** (FR-012):
    - the app and the ZAP container run on a Docker network created with `--internal`, so there is no route out;
    - the ZAP context includes only `^http://app:8000/`;
    - ZAP runs with `-config check.onstart=false`, add-on updates off and the news feed off.
  - **Lockout safety**: the authenticated contexts exclude `/api/login*`, `/api/stepup*` and `/api/webauthn*`. Lockout and rate limits stay with the existing hermetic suites (A07, API4).
  - **Authorization probes** (FR-009): `scripts/quality/dast_authz.py`, run after seeding:
    - **BOLA and BFLA**: the Owner creates a host, a session, a share, a snippet and a token, and records their ids. The Viewer replays every Owner request from `route-matrix.py` that its role does not permit, and expects 404 with no oracle.
    - **BOPLA, mass assignment**: Owner and Viewer `PATCH` and `POST` with extra fields (`role`, `owner_id`, `is_admin`). The stored object must not change.
    - **BOPLA, field exposure**: Viewer responses must not contain secret-class fields (password, key, token, TOTP seed). The field list comes from the response models.
  - **WebSockets**: ZAP's WebSocket scanning is passive only, so `scripts/quality/dast_ws.py` adds active probes with the existing `websockets` test dependency:
    - unauthenticated upgrade;
    - cross-origin upgrade;
    - Viewer attaching to an Owner session;
    - oversized and malformed frames.
  - **Depth** (clarification 3):
    - PR: passive plan, at most 5 minutes, report only;
    - `main` and `v*` tags: active plan, which blocks on unsuppressed high or critical findings.
  - **Suppressions**: `tests/fixtures/quality/dast-suppressions.json`. Each entry names a rule id, a URL regex, a reason and a reviewer. A suppression never matches a different rule (FR-011).
  - **Disclosure** (FR-013, FR-043, FR-046):
    - The public summary shows counts per severity only.
    - ZAP output goes to files, never to the job log.
    - The full report is uploaded sealed with the `qa-dast` key.
    - Fork PRs have no key, so they get counts only and no artifact.
  - **Image identity** (FR-012): on `main` and tags, `dast` builds from the same commit and Dockerfile as `docker-publish`, records its digest in the result, and states the one known difference: `APT_REFRESH` uses its own run id.
  - **Route coverage** (SC-003):
    - HTTP: the share of `route-matrix.py` routes seen in ZAP's message history, ≥ 90%.
    - WebSocket: 100% of WebSocket routes probed by `dast_ws.py`.
    - Spidered paths the code does not declare are reported as "unknown inventory" (warn, API9).
- **Rationale**: ZAP is free and scriptable, has a digest-pinnable image and is widely used for CI DAST.
- **Alternatives considered**:
  - Nuclei: template-based, weak on authenticated crawling.
  - Burp Enterprise: paid.
  - Schemathesis: strong for API contracts. Keep it as a later add-on to R4 using the generated OpenAPI file.

### R8 Formal methods

- **Decision**: TLA+ checked by TLC (`tla2tools.jar`, pinned release, SHA-256 verified) on Temurin Java 21 (`actions/setup-java` pinned by SHA).
  - One directory per protocol under `tests/formal/<protocol>/`:
    - `<Protocol>.tla`;
    - `MC.cfg` (bounded constants and invariants);
    - `Broken.cfg`, which enables a `BUG_*` constant that removes one guard.
  - CI runs both configs. It passes only if `MC.cfg` holds and `Broken.cfg` yields a counterexample (FR-026).
  - Each model's header names its design document, its `INV-NN` and its simplifications (FR-024).
  - Bounds:
    - per change: small constants, at most 2 minutes per model;
    - weekly: larger constants.

  | Protocol (FR-023) | Design source | Key safety property |
  |-------------------|---------------|---------------------|
  | Session attach/detach | `docs/design/SESSION-LIFECYCLE.md` | No session has two owners at once |
  | Step-up grant and expiry | `stepup.py`, `INVARIANTS.md` | No privileged action under an expired or foreign grant |
  | Instance fencing | constitution Factor 6, `instance_fence_test` | At most one gateway serves a data volume |
  | Agent reconnect/supersede | `docs/design/AGENT-63.md`, `agent_supersede_test` | A superseded agent connection never receives input |
  | Share revocation | `shares.py`, `share_scope_test` | No access after revocation is committed |

- **Rationale**: TLA+ is the standard for concurrent protocol design, and TLC is a single Java jar. Counterexample traces map directly to event orders.
- **Alternatives considered**:
  - Apalache: symbolic, needs typing annotations, and a heavier install.
  - Alloy: weaker for temporal properties.
  - P language: .NET toolchain.

### R9 New CI layout and names

- **Decision**: two new workflows. No existing workflow changes.

  | File | `name:` | Triggers | Jobs |
  |------|---------|----------|------|
  | `.github/workflows/qa.yml` | `qa` | PR to `main`, push to `main`, `v*` tags, manual (`depth`, `gate` inputs) | `cov-py`, `cov-web`, `prop`, `formal`, `dast`, `gate` (tags only), `sum` |
  | `.github/workflows/qa-weekly.yml` | `qa-weekly` | `cron: '23 4 * * 1'`, manual dispatch | `fuzz`, `mut`, `formal-deep`, `sum` |

  - `dast` chooses the passive or active plan from the event.
  - All actions are pinned by SHA. Workflow-level `permissions: contents: read`.
  - **Triggers** (FR-035): `pull_request`, `push`, `schedule` and `workflow_dispatch` only. The first step of a manual run fails unless `github.ref == 'refs/heads/main'` (FR-036).
  - **Per-job permissions and secrets** (FR-036):

  | Job | Runs PR code | Permissions beyond `contents: read` | Secrets |
  |-----|--------------|-------------------------------------|---------|
  | `cov-py`, `cov-web`, `prop`, `formal`, `sum` | yes | none | none |
  | `dast` (PR) | yes | none | none |
  | `dast` (`main`, tags, manual) | no | none | `QA_CORPUS_KEY` |
  | `gate` (tags, manual) | no | `issues: read` | none |
  | `fuzz` run steps | no (`main`) | none | `QA_CORPUS_KEY` |
  | `fuzz` report step | no | `issues: write` | `QA_CORPUS_KEY`, `QA_ADVISORY_TOKEN` |
  | `mut` | no (`main`) | `issues: write` | none |
  | `formal-deep` | no | none | none |

  - **Base-branch inputs** (FR-034): on PRs, the gates read `tests/fixtures/quality/*.json` from `git show origin/${{ github.base_ref }}:<path>`, not from the PR head.
  - **CODEOWNERS** (FR-033): a new `.github/CODEOWNERS` assigns the quality paths to the maintainers team. Ruleset and CODEOWNERS changes need an organization owner (FR-032).
- **Rationale**: short, stable names make readable required-check names (`qa / cov-py`). Two files split per-change work from scheduled work.
- **Alternatives considered**: one workflow per method (five files, five summaries, more boilerplate); adding jobs to `docker-publish.yml` (forbidden).

### R10 Summary reports

- **Decision**: each job writes one JSON result that follows [contracts/qa-result.schema.json](contracts/qa-result.schema.json).
  - `scripts/quality/sum.py` merges the results into one table in `$GITHUB_STEP_SUMMARY` (contract: [contracts/summary.md](contracts/summary.md)): one row per method with status, key figure, change against baseline and artifact name.
  - The output is at most 15 lines, and public-safe by construction: no finding detail.
  - Locally, `task qa:sum` prints the same table.
- **Rationale**: one look shows the whole quality state, and the full detail stays in artifacts.
- **Alternatives considered**: per-tool HTML reports only (no overview); a PR comment bot (needs `pull-requests: write` on fork PRs, a risk).

### R11 Release blocking without editing `docker-publish.yml`

- **Finding**: `docker-publish.yml` publishes on `v*` on its own. A new workflow can show a red check, but it can't stop that publish.
- **Decision**:
  - `qa / gate` runs on `v*` tags. It fails if:
    - the active DAST scan has unsuppressed high or critical findings; or
    - any issue labelled `qa:fuzz-triage` is open.
  - The release checklist in `docs/QUALITY.md` requires `qa / gate` to be green before the release is announced.
  - Hard blocking needs one later change to `docker-publish.yml` (`needs:` or `workflow_run` on `qa`). That change is outside this feature and is recorded as follow-up **D1**.
  - On PRs, a repository ruleset makes `qa / cov-py`, `qa / cov-web`, `qa / prop`, `qa / formal` and `qa / sql` required checks (`qa / sql` also runs the configuration check, FR-053, FR-064). That is a repository setting, not code.
- **Rationale**: honours "don't change existing code" and states the gap openly.
- **Alternatives considered**: editing `docker-publish.yml` now (against user input); tag protection rulesets (they can't require checks on tags).

### R12 Taskfile feasibility

- **Verdict**: feasible. Adopted as the local entry point for quality tasks only.
- **Facts**:
  - go-task is one static binary. Local install: a pinned release with checksum.
  - CI does not need it, because workflows call `scripts/quality/*.sh` directly.
  - `Taskfile.yml` is a new file, so the operator-facing `Makefile` stays untouched. The `Makefile` mixes production commands (`deploy`, `upgrade`, `backup`) with `test`.
  - Tasks:
    - `qa` (all fast checks);
    - `qa:cov`, `qa:prop`, `qa:formal`, `qa:dast`;
    - `qa:fuzz`, `qa:mut` (long);
    - `qa:sum`.
- **Costs**:
  - A second task runner exists next to `make`.
  - Constitution Factor 12 says one-off tasks are "exposed as `Makefile` targets", so this needs a MINOR amendment (see plan, Complexity Tracking).
  - `make test` stays the canonical hermetic gate.
- **Alternatives considered**:
  - New `Makefile` targets: needs a Makefile edit, and puts developer QA next to production commands.
  - A plain `scripts/quality/qa.sh` dispatcher: works with no new tool, but has no task list, dependencies or up-to-date checks. It is the fallback if the amendment is rejected.

### R13 Dependency pinning

- **Decision**: `scripts/quality/requirements.txt` with exact pins and `--hash` entries: coverage, hypothesis, cosmic-ray.
  - Full pin inventory (FR-040):
    - Python packages: hashes in `requirements.txt`;
    - `@vitest/coverage-v8`: integrity in `npm-pins.json`;
    - ZAP: image digest;
    - Temurin: `actions/setup-java` by SHA, plus the JDK checksum that the action verifies;
    - `tla2tools.jar`: SHA-256;
    - go-task: release SHA-256;
    - all other actions: by SHA.
  - Weekly scans: `pip-audit` on `requirements.txt`, `npm audit` on the plugin, and Trivy on the ZAP digest. All run in `qa-weekly`.
  - Retention (FR-042): `retention-days: 14` for plain artifacts and 30 for sealed ones.
  - Installed with `pip install --require-hashes` only in `qa*` workflows and local QA tasks. It never enters the image (FR-003).
  - The ZAP image, `tla2tools.jar` and the go-task binary are pinned by digest or checksum.
  - A comment next to each pin says why the standard library is not enough (Principle IV).
  - The shipped-dependency audit (`pip-audit`) is unchanged. `qa-weekly` also runs `pip-audit` on this file.
- **Rationale**: Principle IV without touching `gateway/requirements*.txt`.

### R15 SQL placement check (User Story 6, FR-049 to FR-053)

- **Decision**: Semgrep Community Edition (LGPL-2.1), CLI 1.189.0, pinned with `--hash` in `scripts/quality/requirements.txt`.
  - Local rules only: `scripts/quality/semgrep/sql.yml`. Always run with `--metrics=off` and `--config <local file>`: no registry download, no login, no upload (FR-041, FR-053).
  - Three rule groups:
    - `sql-call`: `$C.execute(...)`, `executemany`, `executescript`, `execute_fetchall`;
    - `sql-text`: string literals that start a SQL statement (`SELECT … FROM`, `INSERT INTO`, `UPDATE … SET`, `DELETE FROM`, `CREATE TABLE`);
    - `sql-formatted`: SQL text passed through an f-string, `%`, `.format` or `+`.
  - Homes: `tests/fixtures/quality/sql-homes.json`, glob and rule per home (FR-050).
    `scripts/quality/sqlgate.py` (stdlib) reads Semgrep's `--json` output and the home map, labels each site, and compares with `tests/fixtures/quality/sql-baseline.json` (FR-052).
  - Baseline key: file, rule, a hash of the normalised line and its occurrence index. Line numbers are not used, so unrelated edits don't break it (same scheme as `mutation-equivalents.json`).
  - Runs in `qa.yml` as job `sql`, blocking on new violations. Local task: `qa:sql`.
- **Trial on the current code** (2026-12-14, read-only):
  - 544 direct database calls, 962 SQL-text literals, all in `gateway/app/` (46 files). None in `agent/`, `scripts/` or `frontend/src/`.
  - The trial rule missed about 500 calls through the `db.fetchone`, `db.fetchall` and `db.execute_returning*` helpers (analysis H5). The rule in T062 adds them, and `sql.sh` cross-checks the count with `grep`.
  - 15 formatted-SQL sites in 8 files, e.g. `backup.py`, `db.py`, `txstore.py`. Each needs a baseline entry with a reason.
  - Connection-type SQL is SQL on the `connection_type` column. `gateway/app/conntypes.py` holds it as fragments (`SQL_IS_AGENT`, `SQL_NETWORK`), so the `exclusive` home is keyed on a column pattern, not a table (analysis H6).
  - Run time: under 1 minute.
- **Rationale**:
  - Semgrep matches code structure, not text, so it ignores comments and strings that only mention SQL words.
  - It is the only tested option that can say both *where* SQL is and *how* it is built, with per-path rules.
  - Output is JSON and deterministic, so the gate and the summary stay simple.
  - `# why:` comment beside the pin (Constitution IV): "Semgrep: structural code search with per-path rules; neither ruff nor the standard library can express SQL homes".
- **Alternatives considered**:
  - **ruff S608** (already used in CI, no new dependency): finds string-built SQL only, 72 hits on the current code with many false positives from `?`-placeholder joins. It cannot express homes. Kept as a possible later lint, not as the gate.
  - **Bandit B608**: same rule as S608, same limit.
  - **CodeQL `py/sql-injection`** (already running): taint analysis from user input. It finds injection, not placement. It stays as is (Assumptions).
  - **sqlfluff, squawk**: lint SQL text or migrations, not where SQL lives.
  - **Custom stdlib `ast` script**: no new dependency, but a home-grown parser is less reliable and needs its own tests. Used only for the gate logic on Semgrep's output.

### R18 Configuration home check (FR-061 to FR-064)

- **Decision**: ruff's banned-API rule `TID251` with a QA-only config, `scripts/quality/ruff-config.toml`, plus a stdlib doc-parity script.
  - Banned: `os.environ`, `os.environb`, `os.getenv`, `os.getenvb`, `os.putenv`. Exempt by `per-file-ignores`: `gateway/app/config.py` only.
  - ruff resolves imports, so `from os import environ` is caught. Text inside strings is not code, so the install script embedded in `api.py` is correctly ignored.
  - ruff is pinned in `scripts/quality/requirements.txt` at the same version as `docker-publish.yml` (0.17.7). `docker-publish.yml` stays unchanged.
  - `confgate.py` reads ruff's `--output-format json`, compares with `config-baseline.json` by file, line hash and occurrence, and checks doc parity.
  - Doc parity: names passed to `_str`, `_num` and `_secret` in `config.py` must appear in `docs/CONFIGURATION.md` and in `.env.example` or `.env.prod.example`, unless exempt.
  - `# why:` beside the pin: "ruff: already the repo's linter; TID251 resolves imports, a grep can't".
- **Trial on the current code** (2026-12-14, 0.3 s):
  - 13 environment reads outside `config.py`, in 8 files: `txstore.py` (4), `hostops.py` (3), and one each in `backup.py`, `bootkeys.py`, `fwddomain.py`, `mqttlink.py`, `netnames.py` and `txhub.py`.
  - The constitution names 3 exceptions: `fwddomain.py`, `netnames.py` and `api.py`. The `api.py` one is text inside an install script, not a read. Six real readers are not named. Each goes in the baseline and as a deferred target.
  - 49 variables read through the `config.py` helpers. 6 are missing from `docs/CONFIGURATION.md`, e.g. `WEBTERM_AGENT_ALLOW_BURST`, `WEBTERM_DATA_DIR`. 22 are missing from both example files.
- **Alternatives considered**:
  - **Semgrep rule**: works, and reuses R15, but needs its own import resolution; ruff already does it, and is already the repo's linter.
  - **pylint `invalid-envvar-*`**: checks argument types only, not where reads happen.
  - **grep**: misses aliased imports and reports strings, e.g. the `api.py` install script.

### R17 API contract testing (FR-057 to FR-060)

- **Decision**: Schemathesis 4.36.1 (MIT), pinned with `--hash` in `scripts/quality/requirements.txt`. It runs in the DAST helper container against the app on `qa-dast`, using the offline OpenAPI from `openapi.py` (T021) and the seeded cookies.
  - Checks on: `not_a_server_error`, `negative_data_rejection`, `content_type_conformance`, `response_schema_conformance`.
  - Check off: `status_code_conformance`, because FastAPI documents only 200 and 422, so every 401, 403 or 404 would be noise.
  - PR: `GET`/`HEAD` only, `--max-time` 3 min, report only. Active: all methods, `--hypothesis-derandomize` with a recorded seed, so a run can be reproduced.
  - Excluded operations: the same as ZAP (`/api/login.*`, `/api/stepup.*`, `/api/webauthn.*`), for lockout safety.
  - No `--report` upload and no Schemathesis.io: `--no-color`, telemetry off (`SCHEMATHESIS_TELEMETRY=false`), output to `.qa/dast/contract/` (FR-041, FR-043).
  - `# why:` beside the pin: "Schemathesis: OpenAPI-driven property tests on Hypothesis (already pinned); ZAP doesn't check request rules or 5xx per operation".
- **Fact that limits it**: no route declares `response_model` or `responses` (0 of 272). The generated OpenAPI has empty response schemas, so `response_schema_conformance` passes vacuously. The run counts these operations (`empty_response_schema`), and declaring response models is a deferred target (product code).
- **Alternatives considered**:
  - **ZAP OpenAPI import** (already in R7): finds web vulnerabilities, but doesn't check contract rules per operation.
  - **Dredd**: example-based, no generation; inactive project.
  - **RESTler**: stateful API fuzzing, heavy (.NET) and slow for a per-change budget.
  - **In-process ASGI run** (`from_asgi`): no container, but needs a seeded database and step-up inside the test process; the container run reuses the DAST seeding.

### R16 Data ownership report (FR-054 to FR-056)

- **Decision**: sqlglot (MIT, pure Python), pinned with `--hash` in `scripts/quality/requirements.txt`, parses each SQL text that Semgrep finds (R15).
  - `scripts/quality/sqlowners.py` (stdlib + sqlglot) reads the Semgrep `--json` output, parses each `sql-text` with `read="sqlite"`, and collects tables from `exp.Table` nodes. CTE names are removed.
  - Reads and writes are split by statement type: `Insert`, `Update`, `Delete`, `Create`, `Drop`, `Alter` write their target table; every other table is a read.
  - The map is `tests/fixtures/quality/sql-owners.json`. Every table of `gateway/app/db.py` `SCHEMA` and `MIGRATIONS` must be in it.
  - Result `sql-owners`, status `warn` when there are foreign writes, never `fail` (FR-056).
  - `# why:` beside the pin: "sqlglot: real SQL parser (SQLite dialect); regex can't split joins, subqueries and CTEs into tables".
- **Trial** (2026-12-14): correct tables for `UPDATE … SET`, a two-table `JOIN`, `INSERT OR REPLACE INTO` and a `WITH … DELETE`. The CTE name appears as a table, so it must be filtered.
- **Starting point** (regex count, to be replaced by the parser): 46 tables written, 9 by one module, 37 by two or more, e.g. `app_settings` by 15 modules.
- **Alternatives considered**:
  - **sqllineage**: built on the same parsers, aimed at warehouse lineage; heavier, no gain here.
  - **CodeQL custom query**: follows SQL through variables to the call, the most complete option, but costly to write and keep. A possible later upgrade.
  - **import-linter, Tach, pytestarch**: enforce module boundaries. They need table access to go through owner modules first, which is a code change (FR-001).
  - **Data catalogs** (DataHub, OpenMetadata): ownership metadata for warehouses, not for application code.

### R14 OWASP coverage map (FR-048)

| OWASP 2025 | Covered by | Notes |
|------------|------------|-------|
| A01 Broken Access Control (incl. SSRF) | `dast_authz.py` (BOLA, BFLA), Viewer pass, `prop` (`netnames` SSRF), formal `shares` and `stepup` | Core focus |
| A02 Security Misconfiguration | ZAP passive and active rules (headers, cookies, CORS) | |
| A03 Software Supply Chain Failures | Existing pip-audit, npm audit and Trivy; FR-040 pins | QA deps scanned weekly |
| A04 Cryptographic Failures | Out of scope for DAST. TLS is terminated by Caddy or Traefik; crypto is covered by existing `keyring`, `signing` and `txformat` suites | Reason recorded |
| A05 Injection | ZAP active scan; `prop` (`cmdguard`, `osc133`, `_csv_cell`, paths); SQL placement check (R15); existing CodeQL | |
| A06 Insecure Design | Formal models (5 protocols) | |
| A07 Authentication Failures | ZAP session and cookie rules. Lockout, TOTP replay and step-up reuse stay with existing `sec_*`, `totp` and `login_*` suites | Excluded from the scan for lockout safety |
| A08 Software or Data Integrity Failures | Existing agent signing and cosign checks; mutation on `signing.py` | |
| A09 Logging and Alerting Failures | Out of scope for DAST. Existing `audit_log` and `security_events` suites | Reason recorded |
| A10 Mishandling of Exceptional Conditions | Fuzzing (unhandled exception = crash), ZAP error-disclosure rules | |

| OWASP API 2023 | Covered by |
|----------------|------------|
| API1 BOLA, API5 BFLA | `dast_authz.py` cross-account replay |
| API2 Broken Authentication | Same as A07 |
| API3 BOPLA | `dast_authz.py` mass-assignment and field-exposure probes |
| API4 Unrestricted Resource Consumption | Out of scope for the scan (disposable instance, lockout safety). Existing `csrf_ratelimit`, `login_burst`, `share_ratelimit` and `agent_flood` suites |
| API6 Sensitive Business Flows | Formal `shares` and `stepup`; Viewer pass |
| API7 SSRF | `prop` (`netnames.target_refused`); ZAP SSRF rules on forward, jump and backup endpoints |
| API8 Security Misconfiguration | Same as A02 |
| API9 Improper Inventory Management | "Unknown inventory" report (spidered paths not in `route-matrix.py`) |
| API10 Unsafe Consumption of APIs | Out of scope: no third-party API calls in the scanned flows. Existing `oidc` and `cloud_backup` suites |

## Open items (not blocking the plan)

- **D1**: wire `qa` into `docker-publish.yml` for hard release blocking. This is a separate change and needs the user's approval to edit an existing workflow.
  - Owner: a repository maintainer.
  - Exit condition: `docker-publish` on `v*` waits for `qa / gate` to succeed.
- **D2**: create the `QA_CORPUS_KEY` and `QA_ADVISORY_TOKEN` secrets and the PR ruleset in `Scrollout/webterm`. These are maintainer actions.
- **D3**: the 46 files that still reference `sm26449` (from the move to Scrollout). `qa` does not depend on them.
