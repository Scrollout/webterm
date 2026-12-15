# Implementation Plan: Testing Methods Upgrade

**Branch**: `001-testing-methods-upgrade` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-testing-methods-upgrade/spec.md`.
Plan input: "don't change the existing code, use new CI with concise names, summary reports. Consider Taskfile feasibility."

## Summary

The feature adds six verification methods on top of the existing suite:

- coverage;
- DAST;
- property-based tests and fuzzing;
- mutation testing;
- formal models;
- a static SQL placement check (User Story 6, added 2026-12-14).

**Approach** ([research.md](research.md)):

- All new work lives in new files:
  - two workflows, `qa` (per change) and `qa-weekly` (scheduled);
  - `scripts/quality/`;
  - `tests/prop/`;
  - `tests/formal/`;
  - `tests/fixtures/quality/`;
  - a `Taskfile.yml`;
  - one doc, `docs/QUALITY.md`.
- No product file changes.
- No existing workflow, test, runner or `Makefile` changes.
- Coverage wraps the unchanged runner through its `PY` hook.
- Every job emits one JSON result, and `sum` turns the results into one short table.

## Technical Context

**Language/Version**:
- Python 3.12 (pinned with `actions/setup-python` on `ubuntu-latest`).
- Node 24 (as `docker-publish.yml`).
- TLA+ on Java 21.
- Agent code under test stays Python 3.6-compatible, read-only.

**Primary Dependencies** (all pinned; R13):
- coverage.py;
- Hypothesis;
- Cosmic Ray;
- `@vitest/coverage-v8` (matching `vitest`);
- OWASP ZAP image (digest);
- `tla2tools.jar` (checksum);
- go-task (local only, checksum);
- Semgrep CE CLI, local rules only, `--metrics=off` (R15);
- sqlglot, SQL parser for the ownership report (R16);
- Schemathesis, API contract tests from the offline OpenAPI (R17);
- ruff (TID251, QA config), configuration home check (R18).

**Storage**:
- Baselines, suppressions and equivalents: JSON in `tests/fixtures/quality/`.
- Fuzz corpus: encrypted Actions cache.
- Reports: CI artifacts; DAST and fuzz detail are encrypted.

**Testing**:
- Existing: `scripts/run-tests.sh` (plain scripts), Vitest, Playwright.
- New:
  - `scripts/quality/prop.sh`;
  - TLC model runs;
  - ZAP plans;
  - `dast_ws.py` probes;
  - Semgrep SQL rules plus `sqlgate.py`.

**Target Platform**:
- GitHub Actions `ubuntu-latest` on `Scrollout/webterm` (public). Maintainer decision 2026-12-15: the QA workflows follow the moving label and pin Python 3.12 with `actions/setup-python`; `docker-publish.yml` stays on `ubuntu-24.04`.
- Linux or WSL developer machines.

**Project Type**: Verification tooling for a web service: FastAPI gateway, React frontend and host agent.

**Performance Goals**:
- `qa` runs in parallel with `docker-publish`. FR-028 is measured directly: median push-to-last-required-check time over 3 PRs before and after delivery, growth ≤ 10 min (SC-008).
- Reference, measured on PR #8 (2026-12-14): `unit-tests` 16.5 min, image build 2.5 min, the existing pipeline about 32 min end to end. This is the fixed FR-028 baseline while the existing workflows stay disabled.
- Weekly job budgets (`qa-weekly`, `timeout-minutes`; GitHub-hosted jobs stop at 360 min): `fuzz` 240 min (30 min × up to 7 property files, plus setup), `mut` 330 min, `formal-deep` 60 min, `deps` 15 min, `triage-audit` and `sum` 10 min each.
  If `mut` hits its limit, modules not run are reported as `warn` "not run" in the summary; they do not block (mutation drops never block).
- Job budgets (`timeout-minutes`), so `qa` ends before the existing pipeline: `cov-py` ≤ 40 min (raised from 30 on 2026-12-15: the first CI run on PR #9 hit 30 min at suite 175 of 180; `run-tests.sh` is frozen, so no sharding), `dast` on PRs ≤ 15 min (60 on active runs, T033), `cov-web`, `prop`, `formal` and `sql` ≤ 5 min each.
- Passive DAST ≤ 5 min.
- Each formal model ≤ 2 min per change.
- SQL check ≤ 2 min per change (SC-011); about 1 min measured. Measured 2026-12-15 (T078): 20 s for the SQL scan and ownership report, 0.2 s for the configuration check. The final rule finds 87 formatted sites, not the 15 of the R15 trial, because it also catches `%` and `+` joins; each is baselined with a reviewed reason.

**Constraints**:
- Zero diff under the product paths:
  - `gateway/app/`;
  - `frontend/src/`;
  - `agent/`;
  - `site/`;
  - `deploy/`;
  - the root kit scripts;
  - `Dockerfile` and `docker-compose*.yml`.
- Zero diff in existing workflows, `scripts/run-tests.sh`, `Makefile`, `package.json` and `gateway/requirements*.txt`.
- The public repo means no finding detail in logs, artifacts or plaintext caches.

**Scale/Scope**:
- About 190 hermetic suites under coverage.
- 7 property and fuzz targets.
- 17 pipeline-security rules (FR-032 to FR-048), mapped to the OWASP CI/CD, Top 10:2025 and API Top 10:2023 lists (research R14).
- 4 mutation modules.
- 5 formal models.
- About 1,040 database calls (544 direct, about 500 through `db.fetchone`, `db.fetchall` and `db.execute_returning*`) and 962 SQL literals in 46 gateway files for the SQL check; 15 formatted sites to baseline, more expected once helper calls are scanned.
- About 280 routes for DAST (from `route-matrix.py`).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Security First | ✅ Pass | DAST targets only the disposable CI instance. Finding detail stays private: encrypted artifacts and private advisories. Seeded credentials are test-only. No secrets go in URLs or logs. No product change, so `THREAT-MODEL.md` needs no change. CI secrets `QA_CORPUS_KEY` and `QA_ADVISORY_TOKEN` are new, and are documented in `docs/QUALITY.md`. Pipeline rules FR-032 to FR-048 apply the OWASP CI/CD Top 10: no `pull_request_target`, no secrets in PR jobs, base-branch baselines, scoped and rotating secrets, and an isolated scan network. |
| II. Invariants | ✅ Pass | Each formal model names its `INV-NN`. No enforcing code changes. |
| III. Tested; gates | ✅ Pass | New suites in `tests/prop/` are registered in `scripts/quality/prop.sh`, which Principle III names as the runner list for property and fuzz suites. `qa / prop` is a required check. Complexity Tracking #2 is resolved. |
| IV. Pinned deps | ✅ Pass | Exact pins with hashes in `scripts/quality/requirements.txt`, Semgrep included with its `# why:` (R15). Images and jars pinned by digest or checksum. A justification sits next to each pin. Nothing enters the image. |
| V. Agent | ✅ Pass | The agent is only imported by tests and read by coverage. No byte of `agent/` changes, so no `AGENT_VERSION` bump. |
| VI. Compatibility | ✅ Pass | No schema, contract or version change. No `CHANGELOG.md` section: no product release. |
| VII. Design system | ✅ N/A | No UI. |
| VIII. Explain the why | ✅ Pass | `docs/QUALITY.md` covers every method (FR-029). Comments are in English. |
| Twelve-factor 12 | ⚠️ Deviation | QA tasks are exposed through `Taskfile.yml`, not `Makefile` targets. See Complexity Tracking #1. |
| Home for everything | ⚠️ Amend | New kinds of artifact need homes before their first file: property suites, formal models, quality tooling and `Taskfile.yml`. See Complexity Tracking #3. |
| Quality gates | ✅ Pass | Constitution v2.0.0: local pre-PR checks (`make test`, lint, Vitest, build) are unchanged; the existing CI workflows are not release gates. The `qa` gates are the required checks. |
| Home table: SQL queries | ✅ Pass | The SQL check enforces the existing rule (owner module, `?` only, connection-type SQL only in `conntypes.py`). It changes no code: existing violations go in a reviewed baseline (FR-052). |

**Gate result**:
- Proceed, provided **amendment v1.1.0** passes through `/speckit-constitution` before the first implementation file lands. That is the first task in `tasks.md`.
- The amendment:
  - adds the homes;
  - allows `Taskfile.yml` as the QA entry point;
  - lets Principle III accept "registered in exactly one runner list: `run-tests.sh` groups or `scripts/quality/prop.sh`".

**Post-design re-check** (after Phase 1):
- The same three items, no new violations.
- Re-checked on 2026-12-14 after User Story 6: no new violation. Semgrep is a pinned QA dependency; its files sit in existing homes (`scripts/quality/`, `tests/fixtures/quality/`).
- The data model and contracts add only JSON files under `tests/fixtures/quality/`, inside the existing fixtures home.

## Project Structure

### Documentation (this feature)

```text
specs/001-testing-methods-upgrade/
├── plan.md              # This file
├── research.md          # Phase 0: decisions R1–R18, open items D1–D3
├── data-model.md        # Phase 1: baselines, suppressions, results, models
├── quickstart.md        # Phase 1: how to validate each method end to end
├── contracts/
│   ├── qa-result.schema.json   # one JSON result per job
│   ├── summary.md              # the summary table format
│   └── taskfile.md             # task names, inputs, exit codes
├── checklists/requirements.md
└── tasks.md             # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

New files only. No existing file changes.

```text

.github/CODEOWNERS         # quality paths → maintainers (FR-033)
.github/workflows/
├── qa.yml                 # name: qa (PR, main, v* tags, manual): cov-py, cov-web, prop, formal, dast, sql, gate, sum
└── qa-weekly.yml          # name: qa-weekly (Mon 04:23 UTC + manual): fuzz, mut, formal-deep, sum

Taskfile.yml               # qa, qa:cov, qa:prop, qa:formal, qa:dast, qa:sql, qa:fuzz, qa:mut, qa:sum

scripts/quality/
├── README.md              # what lives here and why
├── requirements.txt       # coverage, hypothesis, cosmic-ray, semgrep: exact pins + hashes
├── result.py              # writes one qa-result.v1 JSON per job
├── basefile.py            # reads baselines from the base branch
├── sum_check.py           # summary contract check
├── pycov                  # PY wrapper → coverage run -p (passes `-` through)
├── coveragerc             # branch=true, patch=subprocess, source=gateway/app,agent
├── cov.sh                 # run-tests.sh ci under pycov + vitest coverage → results
├── covgate.py             # baseline compare, 0.5 pt tolerance, file deltas
├── prop.sh                # runs tests/prop/*_prop.py (profile: ci | fuzz)
├── fuzz.sh                # time-boxed fuzz loop, encrypted corpus, private reporting
├── seal.py                # HKDF keys (qa-corpus, qa-dast) + AES-GCM, key id header
├── advisory.py            # private advisory draft + generic public issue
├── mut.sh                 # git worktree in $RUNNER_TEMP + cosmic-ray per module
├── mutgate.py             # score vs baseline, equivalents filter, issue per module
├── formal.sh              # TLC: MC.cfg must pass, Broken.cfg must fail
├── openapi.py             # app.openapi() → file (no server, no code change)
├── dast_seed.py           # Owner + Viewer with TOTP, sessions, step-up grants
├── dast_ws.py             # active WebSocket probes
├── apicontract.sh         # Schemathesis on openapi.json, per account (R17)
├── dast_authz.py          # BOLA/BFLA replay, mass assignment, field exposure (Owner → Viewer)
├── npm-pins.json          # sha512 integrity of @vitest/coverage-v8
├── dast.sh                # boot image, seed, run ZAP plan, gate, seal report
├── zap/passive.yaml       # ZAP Automation Framework plan: spider + passive, ≤5 min
├── zap/active.yaml        # + OpenAPI import + active scan, per account
├── dastgate.py            # DAST gate + --self-test
├── mut-modules.json       # module → test suites for mutation
├── sql.sh                 # semgrep (local rules, offline) → sqlgate
├── sqlgate.py             # home map + baseline → in home / outside home / formatted
├── sqlowners.py           # sqlglot: tables per statement → ownership report (report only)
├── ruff-config.toml       # TID251 banned os.environ/getenv outside config.py (R18)
├── config.sh              # ruff → confgate
├── confgate.py            # env-read baseline + doc parity (FR-061 to FR-063)
├── semgrep/sql.yml        # rules: sql-call, sql-text, sql-formatted
└── sum.py                 # merge results → ≤15-line summary table

tests/prop/
├── _profiles.py           # Hypothesis profiles: ci (derandomize, 500) / fuzz
├── paths_prop.py
├── netnames_prop.py
├── agent_frames_prop.py
├── mqtt_prop.py
├── hosts_csv_prop.py
├── cmdguard_prop.py
└── osc133_prop.py         # terminal escape-sequence parsing

tests/formal/
├── session/   {Session.tla, MC.cfg, Broken.cfg}
├── stepup/    {StepUp.tla, MC.cfg, Broken.cfg}
├── fencing/   {Fencing.tla, MC.cfg, Broken.cfg}
├── supersede/ {Supersede.tla, MC.cfg, Broken.cfg}
└── shares/    {Shares.tla, MC.cfg, Broken.cfg}

tests/fixtures/quality/
├── coverage-baseline.json
├── mutation-baseline.json
├── mutation-equivalents.json
├── dast-suppressions.json
├── deferred-targets.json   # unreachable targets (FR-001), as findings
├── dast-selftest/          # planted DAST fixtures (vulnerable/, clean/)
├── api-contract-baseline.json  # accepted existing contract failures (FR-060)
├── sql-homes.json          # SQL homes (FR-050)
├── sql-baseline.json       # accepted existing SQL violations, with reasons (FR-052)
├── sql-owners.json         # table → owner module and sharers (FR-054)
├── config-homes.json       # allowed env reader, doc exemptions (FR-063)
├── config-baseline.json    # existing env reads outside config.py (FR-062)
├── config-selftest/        # planted config violations
└── sql-selftest/           # planted SQL fixtures for the gate self-test

docs/QUALITY.md            # what each method answers, how to run, read, triage
```

**Structure decision**:
- New code goes in the existing homes where they fit:
  - `scripts/` for tooling;
  - `tests/fixtures/` for data;
  - `docs/` for docs;
  - `.github/workflows/` for CI.
- Three new homes need the amendment: `tests/prop/`, `tests/formal/` and `Taskfile.yml`.
- `scripts/quality/` is a subfolder of the existing `scripts/` home.

## Phase summaries

- **Phase 0**: [research.md](research.md). All unknowns are resolved. No NEEDS CLARIFICATION remains.
- **Phase 1**:
  - [data-model.md](data-model.md);
  - [contracts/](contracts/);
  - [quickstart.md](quickstart.md).

**Delivery order**: matches spec priorities. Each slice is independently shippable.

1. **Amendment v1.1.0**, plus `scripts/quality/requirements.txt`, `Taskfile.yml` and the `sum` skeleton.
2. **P1 coverage**: `cov-py` and `cov-web` with the baseline from `main`.
3. **P2 DAST**: passive on PR first, then active on `main` and tags, then `gate`.
4. **P3 property tests and fuzzing**: `prop` per change, then `fuzz` weekly with sealed corpus and advisories.
5. **P4 mutation**: `mut` weekly, with the baseline taken from the first run.
6. **P5 formal**: one model end to end (session), then the other four.
7. **P6 SQL placement**: rules, home map and baseline, then the blocking `sql` job, then the report-only ownership report, then the configuration home check.
8. **Docs**: `docs/QUALITY.md`, the release checklist, then the ruleset and secrets (D2).

## Complexity Tracking

| # | Violation | Why needed | Simpler alternative rejected because |
|---|-----------|------------|--------------------------------------|
| 1 | Factor 12: QA tasks in `Taskfile.yml`, not `Makefile` | The user forbids changes to existing files, and asked to consider Taskfile. The `Makefile` is operator-facing (deploy, upgrade, backup), and developer QA tasks don't belong next to those. | New `Makefile` targets edit an existing file. A plain `qa.sh` dispatcher lists no tasks and has no dependencies; it remains the fallback if the amendment is refused. |
| 2 | Principle III: `tests/prop/*` is not in a `run-tests.sh` group | Registering means editing `run-tests.sh`, which the user forbids. It also needs Hypothesis in `requirements-dev.txt` and a `CONTRIBUTING.md` count change. | **Resolved** by constitution v1.1.0: Principle III names `prop.sh` as an allowed runner list, so this is no longer a deviation. Kept for history. |
| 3 | New homes: `tests/prop/`, `tests/formal/`, `Taskfile.yml` | The constitution requires a home before the first file of a new kind. | No existing home fits TLA+ models or generated-input suites. |
| 4 | Release blocking is soft (`qa / gate` and the checklist) until D1 | Hard blocking needs an edit to `docker-publish.yml`. | Editing it now conflicts with user input. The gap is stated in `docs/QUALITY.md` and tracked as D1. Owner: a maintainer. Exit: `docker-publish` waits for `qa / gate`. |

## Implementation notes (US2, 2026-12-15)

Deviations from the tasks text, found while building and running US2. None breaks the constitution.

- **Helper scripts use the standard library only.** `dast_ws.py` uses a raw socket, not `websockets`. Reason: the helper runs in the product's slim base image with no install step.
- **Route coverage comes from ZAP's HAR export**, not the access log. Reason: the image runs uvicorn with `--no-access-log`.
- **No AJAX spider.** In ZAP 2.17.1 its headless browser keeps ZAP from exiting (> 10 min hang). The active plan imports the full OpenAPI document instead.
- **One ZAP run per account and pass**, not one run with several contexts. Reason: each account needs its own cookie, and a run per account keeps the reports apart.
- **The Viewer is bound to folder `qa-viewer`.** A Viewer scoped to all hosts sees every host, so BOLA probes could not tell "hidden" from "forbidden".
- **Session, share and WebSocket frame probes are deferred** (`tests/fixtures/quality/deferred-targets.json`): the CI instance has no live agent, so these objects cannot be created.
- **Expired suppressions are ignored, not rejected.** A rejected file would fail every run on the day an entry expires; an ignored entry makes its finding count again.
- **Active pass length comes from the job deadline.** The step-up window slides while in use (1 h cap), so a pass may be longer than the 5-min idle TTL.
- **`ubuntu-latest` with `actions/setup-python` 3.12** (maintainer decision), and `cov-py` at 40 min (first CI run).
- **Plain display names** (maintainer request): workflows "Quality checks" and "Quality checks (weekly)"; jobs "Backend test coverage" (`cov-py`), "Frontend test coverage" (`cov-web`), "Live app security scan" (`dast`), "Release gate" (`gate`), "Summary" (`sum`), "Dependency vulnerabilities" (`deps`). Report artifacts: `coverage-backend`, `coverage-frontend`, `security-scan`. Job ids, method ids and result files keep their short names.

## Implementation notes (US3, 2026-12-15)

- **Findings, not fixes** (maintainer direction): a failing property is recorded in `.qa/prop/<suite>.json` and gated by `prop-findings.json` (data-model). FR-018's `@example` regression case goes into a separate `prop_known_*` property, so the generated property keeps exploring.
- **`prop` budget 10 min**, not 5: dependency install takes about 2 min; the suites take about 25 s.
- **Fuzz runs are bounded** (`QA_FUZZ_EXAMPLES`, default 5000) and repeated until the time box ends, so every run writes its report.
- **Fuzz reports only new crashes**: findings already in `prop-findings.json` open no advisory.
- **First findings** (7 properties, 2 deferred targets): a non-ASCII digit in the CSV port gives a 500 on import; the default guard rules miss 5 shell rewrite classes of a flagged command.

## Implementation notes (US4, 2026-12-15)

- **Findings, not fixes**: survivors are recorded in `.qa/mut/report.json` and triaged (T055). Product code is not changed.
- **Parallel shards** (research R6): measured about 40 s per `authz.py` mutant. `mut.sh` runs up to 4 local sessions, each in its own worktree, on disjoint shards. The HTTP worker is rejected: it is unauthenticated and binds every interface.
- **Slices**: a module larger than its weekly budget is split into stable slices; week W runs slice W mod N.
- **Stop signal**: `mut.sh` stops each session's whole process tree, then removes the worktrees. A stopped run exits 143.
- **Suite timeout 30 s**, not 120 s: in a 20-min `authz.py` sample, 50 of 198 test runs hung until 120 s. With 30 s: no hang over 45 s per mutant and 40% more throughput. The slowest suite takes 7.9 s unmutated.

## Implementation notes (US5, 2026-12-15)

- **`tla2tools.jar` v1.7.4**, not v1.8.0: v1.8.0 was published the same day; the older release is pinned by SHA-256.
- **Time as bounded ages** in `StepUp.tla`: absolute timestamps gave over 33 M states in 10 min; ages that stop at limit + 1 give 4356 states.
- **Design finding** (fencing): the owner and mode check runs only at boot. A runtime mode change, a replaced `.lock` and a second boot give two servers. Recorded in `deferred-targets.json` (method `formal`, added to the data model) and `fencing/Finding.cfg`; not fixed here.
- **US4 follow-up fixed here**: the weekly `mut` uploads lacked `include-hidden-files: true`, so `.qa/mut/` would not be uploaded.

