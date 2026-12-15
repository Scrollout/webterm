---

description: "Task list for the testing methods upgrade (coverage, DAST, property/fuzz, mutation, formal)"
---

# Tasks: Testing Methods Upgrade

**Input**: Design documents from `specs/001-testing-methods-upgrade/`

**Prerequisites**:
- [plan.md](plan.md);
- [spec.md](spec.md);
- [research.md](research.md);
- [data-model.md](data-model.md);
- [contracts/](contracts/);
- [quickstart.md](quickstart.md);
- constitution v1.1.0 (amended).

**Tests**: The feature is verification tooling, so the spec itself requires self-checks: negative gate checks, `Broken.cfg` must fail, and the summary leak check. Those are tasks here. No other test tasks are added.

**Organization**: Tasks are grouped by user story, so each story can be implemented and verified on its own.

**Hard constraint (FR-001, SC-009)**: no task may edit an existing file. Every path below is new. The plan's Constraints section lists the frozen paths.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (e.g., US1, US2, US3)
- Include exact file paths in descriptions

## Path Conventions

- Tooling: `scripts/quality/`
- Property suites: `tests/prop/`
- Models: `tests/formal/<protocol>/`
- Data: `tests/fixtures/quality/`
- CI: `.github/workflows/qa.yml`, `.github/workflows/qa-weekly.yml`
- Entry point: `Taskfile.yml`
- Docs: `docs/QUALITY.md`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Pinned dependencies, task entry point and ownership. Every story uses them.

- [X] T001 Create `scripts/quality/requirements.txt`:
  - exact pins with `--hash` for `coverage` (≥ 7.10, for `patch = subprocess`), `hypothesis`, `cosmic-ray` and `semgrep` (1.189.0, research R15) `sqlglot` (research R16) `schemathesis` (4.36.1, research R17) and `ruff` (0.17.7, same as `docker-publish.yml`, research R18);
  - one comment per pin saying why the standard library is not enough (Constitution IV; research R13);
  - generate the hashes with `pip-compile --generate-hashes` or `pip download` plus `pip hash`;
  - confirm that `pip install --require-hashes -r scripts/quality/requirements.txt` works on Python 3.12.
- [X] T002 [P] Create `scripts/quality/npm-pins.json` with `{"@vitest/coverage-v8": {"version": "<exact vitest version from frontend/package-lock.json>", "integrity": "sha512-…", "reason": "<why: Vitest has no built-in coverage provider; v8 is faster than istanbul and needs no code instrumentation>"}}` (research R2, FR-040):
  - JSON can't hold comments, so the `reason` key is the justification that Constitution IV requires;
  - `cov.sh` refuses an entry without a non-empty `reason`.
- [X] T003 [P] Create `Taskfile.yml` (version 3) with the tasks `qa`, `qa:cov`, `qa:prop`, `qa:formal`, `qa:dast`, `qa:dast:active`, `qa:sql`, `qa:config`, `qa:fuzz`, `qa:mut` and `qa:sum` from [contracts/taskfile.md](contracts/taskfile.md):
  - each task calls exactly one `scripts/quality/` script and forwards `{{.CLI_ARGS}}`;
  - a header comment explains that it covers `qa:*` only and that `make` keeps the operator tasks (constitution Factor 12).
- [X] T004 [P] Create `.github/CODEOWNERS` that assigns `scripts/quality/`, `tests/fixtures/quality/`, `tests/prop/`, `tests/formal/`, `Taskfile.yml` and `.github/workflows/qa*.yml` to the maintainers (FR-033).
- [X] T005 [P] Create `scripts/quality/README.md`. One paragraph per script: what it does, its inputs, outputs and exit codes, linked to [contracts/taskfile.md](contracts/taskfile.md). It also documents the `.qa/` output directory and the one-time `echo .qa/ >> .git/info/exclude`, since `.gitignore` is frozen.
  It documents the go-task install: a fixed release version, its SHA-256 per platform (`linux_amd64`, `linux_arm64`, `darwin_arm64`) and the `sha256sum -c` check, with a `# why:` line: "go-task: declarative task runner with dependencies; make stays operator-only (Factor 12)" (Constitution IV, research R12). Tasks also work without it: each task is one script call.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Result format, summary, sealing, base-branch reading and workflow skeletons. Every story writes into these.

**⚠️ CRITICAL**: No user story can finish until this phase is complete.

- [X] T006 Create `scripts/quality/result.py`, a small library:
  - `write_result(method, status, headline, metrics, baseline=None, artifact=None, sealed=False)` writes `.qa/qa-result-<method>.json`, validated against [contracts/qa-result.schema.json](contracts/qa-result.schema.json);
  - add `v`, `commit` (from `GITHUB_SHA` or `git rev-parse HEAD`), `run` and `seconds`;
  - reject non-number metric values (FR-043);
  - validate with a minimal hand-written checker (stdlib only, no `jsonschema` dependency).
- [X] T007 Create `scripts/quality/sum.py` per [contracts/summary.md](contracts/summary.md):
  - read `.qa/qa-result-*.json` and render the ≤ 15-line table in `method` enum order, with the status icons and the signed Δ baseline;
  - show `sealed` for sealed artifacts;
  - add the agent coverage line when present;
  - write to `$GITHUB_STEP_SUMMARY` if it is set, otherwise to stdout;
  - exit 0 always.
- [X] T008 Create `scripts/quality/sum_check.py`, the leak check from contracts/summary.md:
  - build results that carry planted secret-like strings in every field the schema rejects, plus a long `headline`;
  - assert that `result.py` refuses them;
  - assert that no planted string reaches the `sum.py` output;
  - exit 1 on any leak.
- [X] T009 Create `scripts/quality/seal.py` (`seal` and `unseal` subcommands, stdin to stdout or file to file) with the `cryptography` dependency the gateway already has:
  - HKDF-SHA256 from `QA_CORPUS_KEY` (base64, 32 bytes), with labels `qa-corpus` and `qa-dast`;
  - AES-GCM with a random 96-bit nonce;
  - header: magic `QASEAL1`, key id (first 8 hex chars of SHA-256 of the raw key), nonce;
  - a missing key exits 2 with no plaintext fallback (FR-038, FR-039);
  - add a self-test mode `seal.py --self-test` that round-trips data and detects tampering.
- [X] T010 Create `scripts/quality/basefile.py <path>`:
  - print the content of a `tests/fixtures/quality/*.json` file from `origin/$GITHUB_BASE_REF` on pull requests, and from the working tree otherwise;
  - fail if the file is missing on the base branch, unless `--allow-missing` is given, for the first PR that adds it (FR-034).
- [X] T011 Create `.github/workflows/qa.yml`, the skeleton for every per-change job:
  - `name: qa`;
  - triggers: `pull_request` (branches `main`), `push` (branches `main`, tags `v*`) and `workflow_dispatch` with inputs `depth` (`passive`|`active`) and `gate` (bool). No `pull_request_target` and no `workflow_run` (FR-035);
  - workflow `permissions: contents: read`, `runs-on: ubuntu-latest`, `concurrency: qa-${{ github.ref }}`;
  - every action pinned by full SHA with a `# vN` comment, as in `docker-publish.yml`;
  - every job sets `timeout-minutes` from the plan's job budgets (`cov-py` 40, `dast` 15 on PRs and 60 on active runs, all others 5), so `qa` ends before the existing pipeline, or the fixed 32-min reference while it is disabled (FR-028);
  - reuse only the actions the existing workflows already use (`actions/checkout`, `actions/setup-node`, `actions/upload-artifact`, `docker/*`). Pin Python 3.12 with `actions/setup-python` (maintainer decision 2026-12-15: `ubuntu-latest` no longer ships 3.12);
  - every action new to the repository gets a `# why:` comment beside its pin (Constitution IV). Only these four are allowed:
    - `actions/setup-python`: "`ubuntu-latest`'s python3 is not 3.12; the QA pins (hashes) and the product image are 3.12";
    - `actions/download-artifact`: "`sum` must read the other jobs' result files; there is no other in-workflow channel between jobs";
    - `actions/cache`: "the sealed fuzz corpus must survive between weekly runs; artifacts are public and expire";
    - `actions/setup-java`: "TLC needs a JVM; the runner's default Java version is not pinned";
  - a first step in each job that fails a manual run unless `github.ref == 'refs/heads/main'` (FR-036);
  - a `sum` job (`needs: [all]`, `if: always()`) that downloads `qa-result-*` artifacts with `actions/download-artifact` (pinned by SHA, with the `# why:` above) and runs `sum.py` and `sum_check.py`;
  - the job bodies are added by the story phases.
- [X] T012 [P] Create `.github/workflows/qa-weekly.yml`:
  - `name: qa-weekly`;
  - triggers: `schedule: cron '23 4 * * 1'` and `workflow_dispatch`;
  - the same pinning, runner, permissions and main-ref guard as T011, but not T011's time limits;
  - every job sets `timeout-minutes` from the plan's weekly job budgets: `fuzz` 240, `mut` 330, `formal-deep` 60, `deps` 15, `triage-audit` and `sum` 10;
  - a `sum` job with the weekly title;
  - also a `deps` job (FR-040):
    - `pip-audit --strict -r scripts/quality/requirements.txt`;
    - `npm audit --audit-level=high` on the pinned `@vitest/coverage-v8`: in a temporary folder, write a `package.json` with the version from `npm-pins.json` and run `npm install --package-lock-only --ignore-scripts` first (research R13);
    - more scan steps are added by the story phases, e.g. the ZAP image scan in T033. Phase 2 does not depend on any story.
- [X] T013 [P] Create `tests/fixtures/quality/deferred-targets.json` as `[]`, with the shape in `data-model.md` Deferred target.method (enum `prop|mut|dast|sql|config`), Deferred target.target, Deferred target.reason and Deferred target.issue (FR-001, FR-031).

**Checkpoint**: `python3 scripts/quality/sum_check.py` and `python3 scripts/quality/seal.py --self-test` pass, and `qa` runs on a PR with only `sum` green.

---

## Phase 3: User Story 1 - See what the tests reach (Priority: P1) 🎯 MVP

**Goal**: Gateway and frontend coverage on every change, gated against a reviewed baseline. The agent figure is reported, not gated.

**Independent Test**: `task qa:cov` produces per-file and overall figures. Removing a covered call in a scratch copy makes the gate exit 1 and name the files (quickstart §1).

- [X] T014 [P] [US1] Create `scripts/quality/coveragerc`:
  - `[run] branch = true`, `parallel = true`, `patch = subprocess`;
  - `source = gateway/app, agent`;
  - `data_file = .qa/cov/.coverage`;
  - omit `tests/*` and `scripts/*` (research R1).
- [X] T015 [P] [US1] Create `scripts/quality/pycov` (POSIX sh, executable), the `PY` wrapper:
  - if `$1` is `-` or is not an existing file, `exec python3 "$@"`, which covers the `run-tests.sh` stdin preflight;
  - otherwise `exec python3 -m coverage run --rcfile=scripts/quality/coveragerc "$@"`;
  - `python3` comes from `QA_PY`, or `./.venv/bin/python` when present (research R1).
- [X] T016 [US1] Create `scripts/quality/cov.sh`:
  - run the unchanged `PY=scripts/quality/pycov scripts/run-tests.sh ci`, and keep its exit code;
  - then `coverage combine`;
  - with `--with-local` (local only, never in CI), also run `PY=scripts/quality/pycov scripts/run-tests.sh local` before combining. It needs tmux and the real agent, as that group always does. Its exit code is reported, but it doesn't gate (FR-004a);
  - then `coverage json` twice: once for `--include='gateway/app/*'` and once for `--include='agent/*'` (FR-004, FR-004a);
  - then `cd frontend && npm i --no-save --ignore-scripts @vitest/coverage-v8@<pin>`, and compare the recorded integrity in `node_modules/.package-lock.json` with `npm-pins.json` (exit 2 on mismatch, FR-040);
  - then `npx vitest run --coverage.enabled --coverage.provider=v8 --coverage.reporter=json-summary --coverage.reportsDirectory=../.qa/cov/web` (FR-005);
  - then call `covgate.py`;
  - exit 2 on a missing venv or `node_modules`, with the fix printed.
- [X] T017 [US1] Create `scripts/quality/covgate.py`:
  - read the baseline through `basefile.py` (FR-034);
  - compare the gated figures against `data-model.md` Coverage baseline.tolerance;
  - fail when a figure in `data-model.md` Coverage baseline.gateway.line, Coverage baseline.gateway.branch, Coverage baseline.frontend.line or Coverage baseline.frontend.branch drops by more than the tolerance (FR-007);
  - list the top 10 files by drop;
  - list the 10 least-covered security-relevant modules (`data-model.md` Coverage report; modules with an `INV-NN` anchor or a route permission in `gateway/app/authz.py`; SC-002);
  - label the files used only by the `local`, `stack` and `root` groups (names parsed read-only from `scripts/run-tests.sh`) as "not measured in CI";
  - report `data-model.md` Coverage baseline.agent.line and Coverage baseline.agent.branch, never gated (FR-004a). Add a `local_included` metric (0 or 1), and label the figure "CI only" or "CI + local", so the two kinds of figure are never compared as if they were the same;
  - write the results `cov-py` and `cov-web` through `result.py`, plus an `agent_line` metric.
- [X] T018 [US1] Measure the baseline on `main` with `cov.sh`, then create `tests/fixtures/quality/coverage-baseline.json` with:
  - `data-model.md` Coverage baseline.gateway, .frontend and .agent (line and branch, 2 decimals);
  - `data-model.md` Coverage baseline.tolerance = `0.5`;
  - `data-model.md` Coverage baseline.commit = the measured `main` SHA (FR-008).
- [X] T019 [US1] Add the jobs `cov-py` (`timeout-minutes: 40`) and `cov-web` (`timeout-minutes: 5`) to `.github/workflows/qa.yml`:
  - Python 3.12 through `actions/setup-python` (see T011);
  - install `gateway/requirements.txt`, `gateway/requirements-dev.txt` and `--require-hashes -r scripts/quality/requirements.txt`;
  - Node 24 with `npm ci --ignore-scripts`;
  - run `cov.sh`;
  - upload `.qa/cov` as artifact `coverage-backend` or `coverage-frontend` with `retention-days: 14` (FR-042);
  - upload `qa-result-*.json`;
  - no secrets and no extra permissions (research R9 table).
- [X] T020 [US1] Run the US1 negative check from quickstart §1 in a scratch worktree. Record the output and the job wall time in `specs/001-testing-methods-upgrade/checklists/run-log.md` (a new file), so they count against FR-028.

**Checkpoint**: The `qa / cov-py` and `qa / cov-web` checks are green on a PR and red on a planted coverage drop. MVP done.

---

## Phase 4: User Story 2 - Attack the running product (Priority: P2)

**Goal**:
- Passive DAST on every PR.
- Active, authenticated DAST (Owner and Viewer, with step-up) on `main` and tags.
- Cross-account authorization probes and WebSocket probes.
- Sealed detail and a release gate.

**Independent Test**: quickstart §2. Counts by severity, HTTP route coverage ≥ 90%, WebSocket coverage 100%, 0 Viewer 2xx on routes its role does not permit, refusal of any other target, and counts only in the log.

- [X] T021 [P] [US2] Create `scripts/quality/openapi.py`:
  - set a temporary `WEBTERM_DATA_DIR`, import `app.main` as `scripts/route-matrix.py` does, and write `app.openapi()` to `.qa/dast/openapi.json`;
  - also write `.qa/dast/routes.json`, the HTTP and WebSocket route list from `authz.route_perms`, which is the SC-003 denominator;
  - no server, no code change (research R7).
- [X] T022 [P] [US2] Create `scripts/quality/dast_seed.py <base-url>`:
  - with setup token `ci-e2e-token`, create the Owner account;
  - enrol TOTP with a fixed test secret;
  - create a Viewer account with TOTP;
  - log both in and obtain step-up grants;
  - as Owner, create a host, a session, a share, a snippet and a token, and record their ids:
    - the host is a loopback target, which the smoke recipe allows with `WEBTERM_ALLOW_LOOPBACK_TARGETS=1`. Creating the host record needs no live connection;
    - the session: try to create it through the API against that host. If the API needs a live agent or sshd, skip it, add an entry to `tests/fixtures/quality/deferred-targets.json` (`data-model.md` Deferred target.method `dast`, Deferred target.target `session object`, Deferred target.reason), and probe session routes for the Viewer with a random unknown id, which must also return 404;
    - share, snippet and token are plain records and need no agent;
  - write `.qa/dast/seed.json` (cookies, grants, ids, step-up TTL read from the API or config) with mode 0600;
  - `--renew`: re-run step-up for both accounts and refresh only the grants in `seed.json`, so each active pass starts with a full TTL (SC-003);
  - print nothing secret (FR-009, FR-012).
- [X] T023 [P] [US2] Create `scripts/quality/dast_authz.py`:
  - **BOLA and BFLA**: for every route in `routes.json` that the Viewer's role does not permit, replay it as the Viewer with the Owner's object ids, and expect 404 with no oracle;
  - **BOPLA, mass assignment**: `PATCH` and `POST` with `role`, `owner_id` and `is_admin` as both accounts, then re-read and expect no change;
  - **BOPLA, field exposure**: Viewer responses must not contain secret-class field names;
  - emit records shaped as `data-model.md` Authorization probe result.kind (enum `bola|bfla|bopla-assign|bopla-expose`), Authorization probe result.expected and Authorization probe result.got;
  - classify every 2xx-where-404 as high (FR-009, SC-003).
- [X] T024 [P] [US2] Create `tests/fixtures/quality/api-contract-baseline.json` as `[]`, with the entry shape in `data-model.md` Contract baseline.operation, Contract baseline.check, Contract baseline.account, Contract baseline.reason (≥ 20 chars) and Contract baseline.deferred (FR-060). Add one Deferred target with Deferred target.method `dast`, Deferred target.target `response schemas` and Deferred target.reason "0 of 272 routes declare a response model; adding them changes product code".
- [X] T025 [P] [US2] Create `scripts/quality/apicontract.sh <passive|active>`, run inside the DAST helper container (FR-057, FR-058, FR-059, research R17):
  - `schemathesis run .qa/dast/openapi.json --url http://app:<port>` once per account from `seed.json` (`anon`, `owner`, `viewer`), with that account's cookie header;
  - checks `not_a_server_error`, `negative_data_rejection`, `content_type_conformance`, `response_schema_conformance`; `status_code_conformance` off, with the reason in a comment;
  - exclude `/api/login.*`, `/api/stepup.*`, `/api/webauthn.*`, as ZAP does;
  - passive: `--include-method GET --include-method HEAD`, `--max-time 180`; active: all methods, deterministic generation with the seed recorded in the output;
  - telemetry off and no report upload; output to `.qa/dast/contract/`; counts only to the log (FR-041, FR-043);
  - count operations whose OpenAPI response schema is empty (`empty_response_schema`);
  - compare failures with `api-contract-baseline.json` (loaded through `basefile.py`) by Contract baseline.operation, Contract baseline.check and Contract baseline.account; write `.qa/dast/contract/summary.json` with `operations`, `contract_failures`, `contract_baselined`, `empty_response_schema`.
- [X] T026 [P] [US2] Create `scripts/quality/dast_ws.py` with the existing `websockets` dependency. Probe every WebSocket route in `routes.json`:
  - unauthenticated upgrade;
  - wrong `Origin`;
  - Viewer attaching to an Owner session id;
  - an oversized frame and a malformed frame;
  - record per route, so that WebSocket coverage is 100% (SC-003; research R7).
- [X] T027 [P] [US2] Create `scripts/quality/zap/passive.yaml`, a ZAP Automation Framework plan:
  - context include `^http://app:8000/.*` only;
  - spider and AJAX spider capped so the whole run is ≤ 5 min;
  - passive scan wait;
  - JSON report to `/zap/wrk/passive.json` (FR-009).
- [X] T028 [P] [US2] Create `scripts/quality/zap/active.yaml`:
  - one context per account (`anon`, `owner`, `viewer`), excluding `/api/login.*`, `/api/stepup.*` and `/api/webauthn.*`;
  - headers come from replacer rules fed by environment variables;
  - `openapi` import of `/zap/wrk/openapi.json`;
  - spider, then `activeScan` per context, with a time box below the step-up TTL from `seed.json`;
  - the route list is split into passes. Each pass gets a fresh step-up grant from `dast_seed.py --renew` and its own time box, so total route coverage is not limited by one TTL (SC-003);
  - JSON report to `/zap/wrk/active.json` (research R7).
- [X] T029 [P] [US2] Create `tests/fixtures/quality/dast-suppressions.json` as `[]`, with the entry shape in `data-model.md` DAST suppression.rule, DAST suppression.url (anchored, CI host only), DAST suppression.reason (≥ 20 chars), DAST suppression.reviewer, DAST suppression.added and DAST suppression.review_by (≤ added + 180 d) (FR-011).
- [X] T030 [US2] Create `scripts/quality/dastgate.py`:
  - load the suppressions through `basefile.py` (FR-034), and reject entries that break the `data-model.md` DAST suppression rules (empty or short reason, URL not anchored to the CI host, expired `review_by`);
  - map ZAP alerts to `data-model.md` DAST finding.severity and DAST finding.account;
  - apply a suppression only on an exact rule-id match;
  - count `open` findings per severity;
  - in active depth, fail on any `open` high or critical, including `dast_authz.py` highs (FR-010), and on any contract failure from `.qa/dast/contract/summary.json` with check `not_a_server_error` that is not baselined (FR-059, SC-013). Other unbaselined contract failures count as medium;
  - provide `--self-test`: feed the planted fixtures from T031 and assert exit 1 for the vulnerable fixture and exit 0 for the clean one (spec US2 Independent Test);
  - compute HTTP route coverage from the ZAP message history against `routes.json` (≥ 90%), WebSocket coverage from `dast_ws.py` (100%), and the "unknown inventory" count (warn) (SC-003);
  - write result `dast` with numeric metrics only, including `operations`, `contract_failures`, `contract_baselined` and `empty_response_schema`.
- [X] T031 [US2] Create `tests/fixtures/quality/dast-selftest/` with planted known-vulnerable fixtures for `dastgate.py --self-test`:
  - `vulnerable/zap.json`: one high alert on a declared route;
  - `vulnerable/authz.jsonl`: one `data-model.md` Authorization probe result with Authorization probe result.kind `bola`, Authorization probe result.expected `404` and Authorization probe result.got `200`;
  - `clean/`: the same files with the high alert suppressed by a valid entry and with `got` 404;
  - the fixtures are synthetic and contain no real host, URL or secret.
- [X] T032 [US2] Create `scripts/quality/dast.sh <passive|active>`:
  - refuse any `--target` other than the built-in app container (exit 2, FR-012);
  - `docker network create --internal qa-dast`;
  - build the image from the checkout (`docker build --build-arg APT_REFRESH=$GITHUB_RUN_ID`) and record its digest;
  - run it with the smoke recipe environment from `docker-publish.yml`, as container `app` on `qa-dast`;
  - attach a helper container on `qa-dast` to run `dast_seed.py`, `dast_authz.py` and `dast_ws.py`. It uses the same `python:3.12-slim@sha256:…` digest as `Dockerfile` line 13, with a `# why:` comment: "same base as the product image, nothing new to trust";
  - run the ZAP image (pinned `ghcr.io/zaproxy/zaproxy@sha256:…`) on `qa-dast` with `-config check.onstart=false`, add-on updates off and news off. Put a `# why:` comment beside the digest: "OWASP ZAP: free DAST with an automation framework; no stdlib alternative" (Constitution IV);
  - send all tool output to `.qa/dast/` and print counts only (FR-043);
  - in active depth, loop over passes until every declared route has been scanned or less than one pass time box plus 5 minutes is left of the job's `timeout-minutes` (T033), read from `QA_DAST_DEADLINE`; record `routes_pct` per pass and in total;
  - run `apicontract.sh` with the same depth, after the ZAP scan and before the gate;
  - run `dastgate.py`;
  - seal `.qa/dast/*` with the `qa-dast` key when `QA_CORPUS_KEY` is set. On `main` or tags with no key, exit 2 (FR-039);
  - remove the containers and the network in a `trap`.
- [X] T033 [US2] Add the job `dast` to `.github/workflows/qa.yml`. Also add a step to the `deps` job in `.github/workflows/qa-weekly.yml` that scans the ZAP digest from T032 (FR-040). It runs Trivy as the container `aquasec/trivy@sha256:7cced7cae583819fc7806d4cbc0dbbc7cad18b99f7d3e235192e6da8c091045c`, the same digest `security-scan.yml` uses, with the comment `# why: the existing image-cve scanner, reused; nothing new to trust`. Its first step runs `dastgate.py --self-test`, so a gate that can't fail also fails the job (spec US2 Independent Test):
  - depth `passive` on `pull_request`, and `active` on `push` to `main`, `v*` tags, or `workflow_dispatch` with `depth=active`;
  - PR runs get no secrets and no artifact upload, only the result (FR-046);
  - non-PR runs get `QA_CORPUS_KEY` and upload the sealed artifact `security-scan` with `retention-days: 30` (FR-042);
  - permissions per the research R9 table;
  - `timeout-minutes: 15` on PRs and 60 on active runs, exported to the scan as `QA_DAST_DEADLINE` (epoch seconds). The pass loop in T032 starts a new pass only while more than one pass time box plus 5 minutes is left, so the report and seal steps always run.
- [X] T034 [US2] Add the job `gate` to `.github/workflows/qa.yml`:
  - runs on `v*` tags or `workflow_dispatch` with `gate=true`, with `needs: dast` and `permissions: issues: read`;
  - fail if the `dast` or `sql` result is `fail`, or if any open issue carries label `qa:fuzz-triage` (`data-model.md` Fuzz crash, gate rule; FR-027);
  - write result `gate`.
- [ ] T035 [US2] Run quickstart §2 through `workflow_dispatch` with `depth=active`, including three negative checks:
  - a foreign target is refused;
  - a suppression with an empty reason is rejected;
  - the planted vulnerable fixture from T031 makes `dastgate.py` exit 1 (spec US2 Independent Test);
  - in a scratch build where one handler raises, the active contract test fails (SC-013). Do not push a tag (quickstart §7). Record the outcomes and the wall time in `specs/001-testing-methods-upgrade/checklists/run-log.md`.

**Checkpoint**: Passive `qa / dast` runs on PRs in ≤ 5 min. A manual active run produces a sealed report and route coverage, and `qa / gate` reports the release state.

---

## Phase 5: User Story 3 - Survive unforeseen input (Priority: P3)

**Goal**:
- 7 deterministic property suites on every change.
- A weekly time-boxed fuzz campaign with a sealed corpus and private crash reporting.

**Independent Test**: quickstart §3. Two `task qa:prop` runs on the same commit are identical, and a planted false property shows only `crash found, triage pending` in CI.

- [X] T036 [P] [US3] Create `tests/prop/_profiles.py`:
  - register the Hypothesis profiles from `data-model.md` Property target.Profiles: `ci` (`derandomize=True`, `max_examples=500`, `deadline=None`, `database=None`) and `fuzz` (random seed, `max_examples` very large, deadline off, `DirectoryBasedExampleDatabase(.qa/fuzz/db)`), selected by `QA_PROFILE`;
  - provide `run_all(globals())`, which calls every `prop_*` function. Suites are plain scripts run as `python tests/prop/x_prop.py`;
  - provide the allowed-outcome helper from FR-017: accept, or refuse with the handler's documented error type or refusal value; anything else is re-raised as a crash.
- [X] T037 [P] [US3] Create `tests/prop/paths_prop.py`, with properties on `fscopy.check_path` and `fserrors.show_path`:
  - accepted paths never resolve outside their root;
  - `..` and NUL variants are refused;
  - `show_path` never raises on any bytes-decoded string (FR-014, research R4).
- [X] T038 [P] [US3] Create `tests/prop/netnames_prop.py`, with properties on `netnames.valid_host`, `parse_ip`, `classify_ip` and `target_refused`:
  - loopback, link-local, metadata and IPv4-mapped or embedded forms of blocked ranges are always refused (SSRF);
  - `parse_ip` round-trips canonical forms (FR-014).
- [X] T039 [P] [US3] Create `tests/prop/agent_frames_prop.py`:
  - import `agent/ptyd.py` read-only, as the existing agent suites do;
  - find its existing message and frame parse functions, and record the chosen entry points in the module docstring;
  - properties: no unhandled exception on arbitrary bytes; encode then decode round-trips, where an encoder exists;
  - if no parse function is reachable, add an entry to `tests/fixtures/quality/deferred-targets.json` instead (FR-001).
- [X] T040 [P] [US3] Create `tests/prop/mqtt_prop.py`, with properties on `mqtthold.valid_mqtt_id` and `mqttlink.validate_username`, `validate_prefix` and `validate_ca`:
  - generated documents valid against `docs/design/evershell-mqtt-v1.schema.json` are accepted by the contract fixtures' validator;
  - invalid ones are refused with the documented error (FR-014).
- [X] T041 [P] [US3] Create `tests/prop/hosts_csv_prop.py`:
  - export side: `api._csv_cell` neutralises every formula prefix (`= + - @ \t \r`);
  - `_csv_port` and `_csv_bool` accept or refuse, and never raise anything else;
  - import side through the in-process ASGI client pattern used by `tests/hosts_csv_test.py`: arbitrary CSV yields 2xx or 4xx, never 5xx (FR-014).
- [X] T042 [P] [US3] Create `tests/prop/cmdguard_prop.py`, with properties on the public `cmdguard` matching functions:
  - a command that matches a deny rule still matches after whitespace, quoting, `\` line continuation or variable-expansion variants that the shell treats as the same command;
  - rule compilation is bounded in time (FR-014).
- [X] T043 [P] [US3] Create `tests/prop/osc133_prop.py`, with properties on `osc133.Osc133Scanner.feed`:
  - arbitrary byte streams fed in arbitrary chunk splits give the same `snapshot()` as one whole feed;
  - it never raises (FR-014).
- [X] T044 [US3] Create `scripts/quality/prop.sh <ci|fuzz>`:
  - run every `tests/prop/*_prop.py` (the only runner list for these files, constitution III v1.1.0), with `QA_PROFILE` set, a `timeout 420` per suite and a fresh `WEBTERM_DATA_DIR=$(mktemp -d)` (FR-047);
  - fail on any orphan `_prop.py` that is not runnable;
  - count targets and cases;
  - write result `prop` (FR-015, FR-016).
- [X] T045 [US3] Add the job `prop` to `.github/workflows/qa.yml`: the same install as `cov-py`, `prop.sh ci`, result upload, no secrets.
- [X] T046 [P] [US3] Create `scripts/quality/advisory.py`, used by fuzz reporting only:
  - create a private repository security advisory draft through the REST API with `QA_ADVISORY_TOKEN`, using the fields in `data-model.md` Fuzz crash (`topic`, `property`, `exception`, `input_repr`, `seed`, `commit`, `run_url`);
  - open a public issue with label `qa:fuzz-triage` and the title `fuzz: crash found, triage pending (#<opaque id>)`. The opaque id is a random 8-hex token, recorded only in the advisory (FR-045);
  - the issue body is generic and asks for a reason and an advisory link when closing (FR-044);
  - `--audit-closed`: list `qa:fuzz-triage` issues closed since the last run. Reopen any whose closing comment has no reason line and no `GHSA-` advisory id, with a generic comment that names the missing part. It needs `issues: write` only (FR-044, A09);
  - exit 2 when the token is missing (FR-039).
- [X] T047 [US3] Create `scripts/quality/fuzz.sh [--minutes N]`:
  - restore the corpus from `.qa/fuzz/db.sealed` and unseal it with the `qa-corpus` key;
  - run each `tests/prop/*_prop.py` with `QA_PROFILE=fuzz` in a loop until its time box ends (default 30 min, SC-005);
  - capture stdout and stderr to `.qa/fuzz/<topic>.log`, never to the console (FR-043);
  - collect failures into `.qa/fuzz/crashes.json`;
  - re-seal the database;
  - print only `crash found, triage pending` or `no crash` per run;
  - write result `fuzz` (status `fail` on a new crash, FR-027);
  - locally, with no key, keep everything in `.qa/fuzz/` and skip sealing.
- [X] T048 [US3] Add the job `fuzz` to `.github/workflows/qa-weekly.yml`:
  - `actions/cache` (pinned by SHA, with the `# why:` from T011) with key `qa-fuzz-<keyid>-${{ github.run_id }}` and restore prefix `qa-fuzz-<keyid>-`, holding only `.qa/fuzz/db.sealed` (`data-model.md` Fuzz corpus);
  - run steps with `QA_CORPUS_KEY` only;
  - a final `report` step, run only if `crashes.json` is non-empty, with `QA_ADVISORY_TOKEN` and `issues: write`, which calls `advisory.py`;
  - upload a sealed artifact with 30-day retention (FR-042, research R9 table);
  - a `triage-audit` job that runs `advisory.py --audit-closed` every week, with `issues: write` only and no other secret (FR-044).
- [ ] T049 [US3] Run quickstart §3, including a planted false property in a scratch branch. Confirm: a shrunk input locally; in a manual `qa-weekly` run, a log with no input, one private advisory draft and one generic issue. Then add the shrunk input as an `@example` regression case (FR-018), delete the test advisory and issue, and record the outcome in `checklists/run-log.md`.

**Checkpoint**: `qa / prop` is green and deterministic. A weekly fuzz run keeps a sealed corpus and reports crashes privately.

---

## Phase 6: User Story 4 - Prove the tests would notice (Priority: P4)

**Goal**: Weekly mutation scores for 4 security modules. Survivors get triaged, and drops open public issues with no diff.

**Independent Test**: quickstart §4. `task qa:mut -- gateway/app/authz.py` gives a score and survivors, and `git status` is clean afterwards.

- [X] T050 [P] [US4] Create `scripts/quality/mut-modules.json`, mapping each module to its existing suites (research R6):
  - `gateway/app/authz.py` → `route_auth`, `rbac_matrix`, `rbac_escalation`, `rbac_filter`;
  - `gateway/app/stepup.py` → `stepup`, `sec_stepup_hardening`, `sec_stepup_cap`, `sec_stepup_factor`;
  - `gateway/app/signing.py` → `signing`, `agent_update_signing`, `signing_api`;
  - `gateway/app/shares.py` → `share_scope`, `share_ratelimit`, `share_presence`;
  - plus a per-module time budget.
- [X] T051 [P] [US4] Create `tests/fixtures/quality/mutation-equivalents.json` as `[]`, with the entry shape in `data-model.md` Equivalent mutant.file, Equivalent mutant.operator, Equivalent mutant.line_sha (SHA-256 of the stripped source line), Equivalent mutant.occurrence and Equivalent mutant.reason (≥ 20 chars) (FR-022).
- [X] T052 [US4] Create `scripts/quality/mut.sh [module]`:
  - `git worktree add "$RUNNER_TEMP or mktemp"/mut HEAD`, with a `trap` that runs `git worktree remove --force` on every exit (FR-021, FR-047);
  - inside it, a fresh `WEBTERM_DATA_DIR`;
  - per module, write a Cosmic Ray config whose `test-command` runs the mapped suites (`python3 tests/<t>_test.py`, and any `tests/prop/<topic>_prop.py` listed for the module in `mut-modules.json`) with a timeout;
  - run `cosmic-ray init`, `exec` and `dump`, and write `.qa/mut/<module>.jsonl`;
  - never touch the main checkout.
- [X] T053 [US4] Create `scripts/quality/mutgate.py`:
  - drop equivalents matched on `data-model.md` Equivalent mutant.file, .operator, .line_sha and .occurrence;
  - compute `data-model.md` Mutation result.score = killed / (killed + survived) per module;
  - also compute the SC-006 score with survivors listed in `deferred-targets.json` (method `mut`) left out of the denominator, and report both figures;
  - compare with `data-model.md` Mutation baseline.score, read through `basefile.py`;
  - list each module in `mut-modules.json` with no Cosmic Ray results as "not run" (e.g. the job hit its 330-min limit); this is `warn`, not `fail`;
  - write result `mut` (`warn` on a drop, never `fail`, FR-027);
  - with `GH_TOKEN` present and a drop, open or update one public issue per module with label `qa:mutation`. It lists `{file, line, operator}` only and no diff (FR-020). The diff stays in the 14-day artifact.
- [X] T054 [US4] Add the job `mut` to `.github/workflows/qa-weekly.yml`: install, `mut.sh` for all modules, `mutgate.py`, `permissions: issues: write`, no secrets, artifact `mut` with `retention-days: 14`.
- [ ] T055 [US4] After the first weekly run, create `tests/fixtures/quality/mutation-baseline.json` with `data-model.md` Mutation baseline.score and Mutation baseline.commit per module. Triage every survivor, within two runs, into one of three outcomes (FR-022, SC-006):
  - **killed** by a new property suite in `tests/prop/`, added to the module's test command in `scripts/quality/mut-modules.json`. This is allowed because it is a new file;
  - **equivalent**: an entry in `mutation-equivalents.json` with a reason;
  - **deferred**: it needs a change to an existing suite, which is frozen here, so it gets an entry in `deferred-targets.json` (`data-model.md` Deferred target.method `mut`).

**Checkpoint**: A weekly mutation run reports scores, and `git status` stays clean.

---

## Phase 7: User Story 5 - Prove the critical protocols are correct (Priority: P5)

**Goal**: 5 TLA+ models. Each holds under `MC.cfg`, and each `Broken.cfg` must be caught. They are checked per change and weekly at greater depth.

**Independent Test**: quickstart §5. 5 of 5 hold, 5 of 5 bugs are caught, and each model takes ≤ 2 min.

- [X] T056 [US5] Create `scripts/quality/formal.sh [--deep]`:
  - download the pinned `tla2tools.jar` (exact release URL) and verify its SHA-256, which is held in the script (FR-040). Put a `# why:` comment beside the pin: "TLC model checker for TLA+; no Python equivalent for exhaustive interleaving checks" (Constitution IV);
  - for each `tests/formal/*/`: run TLC on `MC.cfg`, which must report no violation, and on `Broken.cfg`, which must report a violation, each under `timeout 120` (or `MC-deep.cfg` with `--deep`);
  - capture states, distinct states, depth and seconds;
  - fail unless every model has `mc = pass` and `broken = caught` (`data-model.md` Formal model.MC.cfg, Formal model.Broken.cfg and Formal model.Header comment; FR-026);
  - write result `formal` or `formal-deep`.
- [X] T057 [P] [US5] Create `tests/formal/session/Session.tla`, `MC.cfg` and `Broken.cfg`:
  - attach, detach, reconnect and take-over from `docs/design/SESSION-LIFECYCLE.md`;
  - invariant: no session has two owners at once;
  - `BUG_NO_OWNER_CHECK` removes the guard;
  - header: design doc, `INV-NN` from `docs/design/INVARIANTS.md`, bounds each with a one-line justification, and simplifications (FR-024).
- [X] T058 [P] [US5] Create `tests/formal/stepup/StepUp.tla`, `MC.cfg` and `Broken.cfg`:
  - grant, use, expiry, and a foreign grant from `gateway/app/stepup.py`;
  - invariant: no privileged action under an expired or foreign grant;
  - `BUG_SKIP_EXPIRY`;
  - header as in T057.
- [X] T059 [P] [US5] Create `tests/formal/fencing/Fencing.tla`, `MC.cfg` and `Broken.cfg`:
  - gateways racing for one data volume (constitution Factor 6, `tests/instance_fence_test.py`);
  - invariant: at most one gateway serves the volume;
  - `BUG_NO_FENCE_TOKEN`;
  - header as in T057.
- [X] T060 [P] [US5] Create `tests/formal/supersede/Supersede.tla`, `MC.cfg` and `Broken.cfg`:
  - agent connect, reconnect and supersede (`docs/design/AGENT-63.md`, `tests/agent_supersede_test.py`);
  - invariant: a superseded connection never receives input;
  - `BUG_LATE_SUPERSEDE`;
  - header as in T057.
- [X] T061 [P] [US5] Create `tests/formal/shares/Shares.tla`, `MC.cfg` and `Broken.cfg`:
  - share create, use and revoke (`gateway/app/shares.py`, `tests/share_scope_test.py`);
  - invariant: no access after revocation is committed;
  - `BUG_STALE_GRANT`;
  - header as in T057.
- [X] T062 [US5] Add the job `formal` to `.github/workflows/qa.yml`: `actions/setup-java` (Temurin 21, pinned by SHA, with the `# why:` from T011; the action verifies the JDK checksum), `formal.sh`, result upload, no secrets. Add the job `formal-deep` to `.github/workflows/qa-weekly.yml` with `formal.sh --deep`.
- [X] T063 [US5] Run quickstart §5. Record per-model states and seconds in `checklists/run-log.md`. Any counterexample against the current design is recorded in `deferred-targets.json` for a separate fix (FR-031). It is not fixed here.

**Checkpoint**: `qa / formal` is green, with 5 of 5 holding and 5 of 5 bugs caught.

---

## Phase 8: User Story 6 - Keep SQL in its home (Priority: P6)

**Goal**: A blocking per-change check that reports every SQL site as in home, outside home or formatted, against a reviewed home map and baseline (research R15).

**Independent Test**: quickstart §5a. Exit 0 on the current code, and `sqlgate.py --self-test` exits 1 on both planted fixtures.

- [X] T064 [P] [US6] Create `scripts/quality/semgrep/sql.yml` with three rules (FR-049, FR-051):
  - `sql-call`: `$C.execute(...)`, `$C.executemany(...)`, `$C.executescript(...)`, `$C.execute_fetchall(...)`, and the gateway helpers that take SQL as the first argument: `$C.fetchone($SQL, ...)`, `$C.fetchall($SQL, ...)`, `$C.execute_returning($SQL, ...)`, `$C.execute_returning_all($SQL, ...)` (`gateway/app/db.py`; about 500 calls). Requiring `$SQL` excludes the no-argument cursor `fetchone()` and `fetchall()`;
  - `sql-text`: `pattern-regex` for string literals that start with an uppercase SQL keyword **and** a second SQL token in the same literal:
    - `SELECT\s+(DISTINCT\s+)?[\w*.(]` (a column or `*` must follow, so the tag name `'SELECT'` alone doesn't match);
    - `INSERT\s+(OR\s+\w+\s+)?INTO\s`, `REPLACE\s+INTO\s`;
    - `UPDATE\s+\w+\s+SET\s`;
    - `DELETE\s+FROM\s` (so the HTTP method `'DELETE'` doesn't match);
    - `CREATE\s+(UNIQUE\s+)?(TABLE|INDEX|TRIGGER|VIEW)\s`;
    - `WITH\s+(RECURSIVE\s+)?\w+\s+AS\s*\(`.
    Uppercase only: the gateway writes SQL in uppercase (1,059 of 1,136 keyword-start strings), and lowercase matches are mostly UI text. `FROM` is not required, so a query split across adjacent strings still matches on its first part; its call site is counted by `sql-call` in any case. Add a second copy with `languages: [generic]` so TypeScript, JavaScript and shell files are scanned too;
  - `sql-formatted`: two forms:
    - SQL text passed to a `sql-call` through an f-string, `%`, `.format(...)` or `+`;
    - an f-string, `%`, `.format(...)` or `+` expression whose text matches the `sql-text` pattern, wherever it is assigned or returned, e.g. `q = f"SELECT … {x}"` (spec edge case "SQL text built in one module and run in another");
  - a header comment: local rules only, never `--config auto` or a registry rule.
- [X] T065 [P] [US6] Create `tests/fixtures/quality/sql-homes.json` per `data-model.md` SQL home map.id, SQL home map.kind, SQL home map.globs and SQL home map.patterns (FR-050):
  - `schema`: `gateway/app/db.py`;
  - `owner-modules`: `gateway/app/*.py`;
  - SQL home map.excluded entries per `data-model.md` SQL home map.excluded.glob and SQL home map.excluded.reason (≥ 20 chars): `scripts/e2e-*`, `scripts/*-test.*`, `scripts/load-test.mjs`, `scripts/smoke-boot.mjs`, `scripts/ftps-fixture.py`, `scripts/run-tests.sh` (test harness, FR-049). `scripts/backup.sh` is **not** excluded: it ships in the deploy kit;
  - SQL home map.crosscheck_known starts as `[]`; later entries follow `data-model.md` SQL home map.crosscheck_known.file, SQL home map.crosscheck_known.delta (signed int) and SQL home map.crosscheck_known.reason (≥ 20 chars);
  - `conntypes`: kind `exclusive`, glob `gateway/app/conntypes.py`, SQL home map.patterns `["(?i)\\bconnection_type\\b"]`. Connection-type SQL is SQL on the `connection_type` column, held today as fragments such as `SQL_IS_AGENT` and `SQL_NETWORK` in that module.
- [X] T066 [P] [US6] Create `tests/fixtures/quality/sql-selftest/`, synthetic only:
  - `outside/scripts/x.py`: one `con.execute("SELECT 1 FROM hosts WHERE id=?", (1,))`;
  - `outside/gateway/app/w.py`: one `db.fetchone("SELECT coalesce(connection_type,'agent') FROM hosts WHERE id=?", 1)`, outside the `conntypes` home;
  - `formatted/gateway/app/y.py`: one `con.execute(f"SELECT * FROM users WHERE name='{n}'")`;
  - `clean/gateway/app/z.py`: one parameterised query;
  - `clean/frontend/src/decoy.ts`: non-SQL decoys that must not match: `fetch(url, {method: 'DELETE'})`, `el.tagName === 'SELECT'`, `"Delete host?"`, `"Update available"`, `"Select a file"`. The self-test also asserts zero `sql-text` sites in this file (H7).
- [X] T067 [US6] Create `scripts/quality/sqlgate.py` (stdlib only):
  - read Semgrep `--json` output and `sql-homes.json`; label each site with `data-model.md` SQL site.status and SQL site.home;
  - an `exclusive` home makes any `sql-text` or `sql-formatted` site whose text matches one of its SQL home map.patterns, outside its globs, `outside-home`;
  - `--root <dir>` (default: repo root) resolves home globs relative to that folder;
  - validate `sql-homes.json` first and exit 2 on any violation: an SQL home map.excluded.reason or SQL home map.crosscheck_known.reason shorter than 20 chars, a missing SQL home map.excluded.glob or SQL home map.crosscheck_known.file, or an SQL home map.crosscheck_known.delta that is not an integer;
  - drop sites under each SQL home map.excluded.glob before labelling, and refuse an `excluded` glob that matches a product path listed in `data-model.md` SQL home map (exit 2);
  - match against `sql-baseline.json` by `data-model.md` SQL baseline.file, SQL baseline.rule, SQL baseline.line_sha and SQL baseline.occurrence; refuse entries whose SQL baseline.reason is shorter than 20 chars, and entries with SQL baseline.defect `true` without a Deferred target with Deferred target.method `sql` (FR-052);
  - exit 1 on any `outside-home` or `formatted` site not in the baseline; report stale entries as `warn`;
  - write the full site list to `.qa/sql/sites.json` (artifact) and only counts to the log (FR-043);
  - `--self-test`: run Semgrep on each case folder under `tests/fixtures/quality/sql-selftest/` with `--root` set to that folder, and assert exit 1 for `outside` and `formatted`, exit 0 for `clean`;
  - write result `sql` with metrics `sites`, `in_home`, `outside_home`, `formatted`, `baselined`, `stale`.
- [X] T068 [US6] Create `scripts/quality/sql.sh`:
  - run `semgrep scan --metrics=off --disable-version-check --config scripts/quality/semgrep/sql.yml --json` on `gateway/ agent/ frontend/src/ scripts/ deploy/` and the root kit scripts, excluding `tests/`, `docs/` and `scripts/quality/`;
  - fail with exit 2 if `semgrep` is missing or not the pinned version;
  - then `sqlgate.py`; time the run and fail if it takes over 120 s (SC-011);
  - cross-check (SC-011, 100% of call sites), per file, on the same paths minus SQL home map.excluded:
    - `grep -E '\.(execute|executemany|executescript|execute_fetchall|fetchone|fetchall|execute_returning|execute_returning_all)\(\s*($|[^)[:space:]])'`, skipping comment lines. The `($|…)` tail counts a call whose arguments start on the next line, and skips no-argument cursor calls. It counts about 1,043 calls in `gateway/app/` today;
    - Semgrep side: distinct `(file, start line)` pairs of `sql-call` sites, so a call split over several lines counts once, on its first line, like `grep`;
    - a per-file difference fails with exit 2 and names the file, unless an entry has SQL home map.crosscheck_known.file equal to that file and SQL home map.crosscheck_known.delta equal to the difference. A known entry whose delta no longer matches is reported as stale (warn);
- [X] T069 [US6] Run `sql.sh` on the current code. Create `tests/fixtures/quality/sql-baseline.json` with one entry per existing `outside-home` or `formatted` site (15 formatted sites expected from the R15 trial):
  - review each site and write a reason, e.g. "table name from a fixed tuple, values use ?";
  - review `scripts/backup.sh`: it runs SQL outside the gateway and ships in the deploy kit, so each of its sites gets a baseline entry with a reason, or a deferred finding;
  - set `defect: true` for any site where a value reaches SQL text, and add a matching entry in `deferred-targets.json` (method `sql`); it is fixed in a separate change, not here (FR-001, FR-031).
- [X] T070 [P] [US6] Create `tests/fixtures/quality/sql-owners.json` per `data-model.md` Table-owner map.owner, Table-owner map.sharers, Table-owner map.sharers[].module, Table-owner map.sharers[].ops and Table-owner map.sharers[].reason (≥ 20 chars) (FR-054):
  - one key per table in `gateway/app/db.py` `SCHEMA` and `MIGRATIONS`;
  - owner: the module whose name or domain matches the table; when unclear, the module with the most writes, with "proposed, needs review" in a `_note` key;
  - sharers: `db` with `ddl`, `insert` and `update` on every table ("migrations rewrite every table"), and `erasure` with `delete` on every table that holds personal data;
  - no other current writer is added: each shows up as a foreign write, which is the point of the report.
- [X] T071 [US6] Create `scripts/quality/sqlowners.py` (stdlib + sqlglot), report only (FR-055, FR-056):
  - validate `sql-owners.json` first and exit 2 on a missing Table-owner map.owner, an empty Table-owner map.sharers[].ops, or a Table-owner map.sharers[].reason shorter than 20 chars;
  - read the Semgrep `--json` output from `sql.sh`; parse each `sql-text` site with `sqlglot.parse_one(text, read="sqlite")`; collect `exp.Table` names, drop CTE names, and split writes (`Insert`, `Update`, `Delete`, `Create`, `Drop`, `Alter` target) from reads;
  - the writing module is the file's module name; emit `data-model.md` Ownership finding.kind `foreign-write`, `unowned` or `unparsed`, with Ownership finding.table, Ownership finding.module, Ownership finding.op, Ownership finding.file and Ownership finding.line;
  - write findings to `.qa/sql/owners.json` (artifact) and counts only to the log (FR-043);
  - write result `sql-owners`: status `warn` when `foreign_writes` or `unowned` > 0, else `pass`; never `fail`; metrics `tables`, `owned`, `unowned`, `foreign_writes`, `unparsed`;
  - exit 2 only if fewer than 95% of SQL texts parse (SC-012), so a broken parser can't pass silently;
  - add one Deferred target with Deferred target.method `sql`, Deferred target.target `ownership gate` and Deferred target.reason "blocking needs table access moved to owner modules, a code change" (FR-056).
- [X] T072 [P] [US6] Create `scripts/quality/ruff-config.toml` (FR-061, research R18): `select = ["TID251"]`; `banned-api` for `os.environ`, `os.environb`, `os.getenv`, `os.getenvb`, `os.putenv`, each with the message "read config only in gateway/app/config.py (constitution Factor 3)"; `per-file-ignores` exempting `gateway/app/config.py` only. A header comment says it is QA-only and does not change the repo's own lint.
- [X] T073 [P] [US6] Create `tests/fixtures/quality/config-homes.json` per `data-model.md` Config home file.readers, Config home file.doc_exempt[].var and Config home file.doc_exempt[].reason (≥ 20 chars). Add one exemption per variable that is undocumented today (6 missing from `docs/CONFIGURATION.md`, 22 missing from both example files in the R18 trial), each reviewed with a reason. If a variable should be documented, add a Deferred target (method `config`) instead, because operator docs are a separate change.
- [X] T074 [P] [US6] Create `tests/fixtures/quality/config-selftest/`, synthetic only: `outside/gateway/app/a.py` with `os.getenv("WEBTERM_X")`; `alias/gateway/app/b.py` with `from os import environ` and `environ["WEBTERM_Y"]`; `undoc/gateway/app/config.py` with `_str("WEBTERM_X_TEST", "")` and empty docs; `clean/gateway/app/c.py` with an install-script string containing `os.environ.get("WT_INSECURE")`, which must not be reported.
- [X] T075 [US6] Create `scripts/quality/confgate.py` (stdlib) and `scripts/quality/config.sh` (FR-061 to FR-064):
  - `config.sh`: `ruff check --config scripts/quality/ruff-config.toml --output-format json gateway/app`, then `confgate.py`; exit 2 if ruff is not the pinned version;
  - `confgate.py` validates `config-homes.json` (exit 2 on a Config home file.readers other than `["gateway/app/config.py"]` or a Config home file.doc_exempt[].reason shorter than 20 chars) and `config-baseline.json` (exit 2 on a Config baseline.reason shorter than 20 chars or a Config baseline.deferred without a matching Deferred target);
  - match ruff findings against the baseline by Config baseline.file, Config baseline.line_sha and Config baseline.occurrence; exit 1 on a new read; report stale entries as warn (FR-062);
  - doc parity: collect names passed to `_str`, `_num` and `_secret` in `config.py` with `ast`; exit 1 on a name missing from `docs/CONFIGURATION.md`, or from both `.env.example` and `.env.prod.example`, unless it matches a Config home file.doc_exempt[].var (FR-063);
  - `--self-test` with `--root` per case folder of `config-selftest/`: exit 1 for `outside`, `alias` and `undoc`, exit 0 for `clean`;
  - write result `config` with metrics `env_reads`, `env_new`, `env_baselined`, `vars`, `undocumented`; counts only to the log (FR-043); fail if the run takes over 30 s (SC-014).
- [X] T076 [US6] Run `config.sh` and create `tests/fixtures/quality/config-baseline.json` with the 13 existing reads from the R18 trial, each with a reason and a Deferred target (method `config`). Record in a Deferred target that the constitution's exception list is out of date: `api.py` is not a reader, and 6 readers are not named.
- [X] T077 [US6] Add the job `sql` to `.github/workflows/qa.yml`: runner `python3`, `pip install --require-hashes -r scripts/quality/requirements.txt`, `sqlgate.py --self-test`, then `sql.sh`, then `sqlowners.py` (only exit 2 fails the job), then `confgate.py --self-test` and `config.sh` (FR-064), result upload, plain artifact `sql` (14 days), no secrets, no network after install (FR-053).
- [X] T078 [US6] Run quickstart §5a, including the self-tests, the ownership report and the configuration home check. Record counts and seconds in `checklists/run-log.md`. Send the tables whose owner is marked "proposed, needs review" to a maintainer.

**Checkpoint**: `qa / sql` is green on `main`, red on a planted violation, and runs in ≤ 2 min.

---

## Phase 9: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, the OWASP map, repository settings and final validation.

- [X] T079 Create `docs/QUALITY.md` (FR-029). For each method: what it answers, how to run it (`task` and the script), how to read the summary and the artifact, and how to handle a finding. Also include:
  - the OWASP Top 10:2025 and API Top 10:2023 map from research R14 (FR-048);
  - fix-time targets (critical 7 d, high 30 d, medium 90 d) and triage within 7 days (FR-031);
  - secret setup and rotation for `QA_CORPUS_KEY` and `QA_ADVISORY_TOKEN` (FR-037, FR-038);
  - retention (FR-042);
  - the release checklist (`qa / gate` green before announcing);
  - the soft-block gap and its exit condition D1.
- [X] T080 [P] Write `specs/001-testing-methods-upgrade/checklists/settings.md`, the maintainer steps for D2. Org owners create:
  - the ruleset requiring `qa / cov-py`, `qa / cov-web`, `qa / prop`, `qa / formal`, `qa / sql` (FR-053, FR-064) and code-owner review (FR-032);
  - the secrets `QA_CORPUS_KEY` (`openssl rand -base64 32`) and `QA_ADVISORY_TOKEN` (fine-grained, this repository only, *Repository security advisories: write*, ≤ 90 days);
  - the labels `qa:fuzz-triage` and `qa:mutation`.
- [X] T081 Run the scope guard from quickstart §0 and confirm empty output (SC-009). Also confirm that no existing file appears in `git diff --name-status main...HEAD` with status other than `A`, apart from `specs/`. Then check three rules that hold by design:
  - FR-003: build the image and confirm that no path under `scripts/quality/`, `tests/` or `Taskfile.yml` is in it, and that `pip list` inside it shows none of the QA packages;
  - FR-030: run `scripts/check-doc-counts.sh` and confirm it passes with the new `tests/prop/` suites in place;
  - FR-041: grep `.github/workflows/qa*.yml` and `scripts/quality/` for outbound hosts. Only `github.com`, `api.github.com`, `ghcr.io`, the pinned download hosts for pins (PyPI, npm, the `tla2tools` release) and the internal `qa-dast` network may appear.
- [ ] T082 Run `task qa` and `task qa:sum` locally, then open the PR to `main`. Confirm each `qa` job ends within its budget (`cov-py` ≤ 40 min, PR `dast` ≤ 15 min, the others ≤ 5 min; plan Performance Goals) and that `qa` ends before the existing pipeline, or within the fixed 32-min reference while it is disabled (FR-028, SC-008). Record the push-to-last-required-check time of this PR, and of the last 3 merged PRs before it, from `gh run list`; the median growth MUST be ≤ 10 min. Confirm one summary table of ≤ 15 lines, and `sum_check.py` green. Record the result in `checklists/run-log.md`.
- [ ] T083 Run the full quickstart §7 (PR, manual `qa-weekly`, manual `qa` with `depth=active` and `gate=true`). Confirm that each SC-001 to SC-014 is met or has a dated reason in `checklists/run-log.md`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies.
- **Foundational (Phase 2)**: depends on Phase 1. Blocks every story.
- **US1 to US6 (Phases 3 to 8)**: each depends only on Phase 2. They are independent of each other.
- **Polish (Phase 9)**: T079 and T080 can start after Phase 2. T081 to T083 need every story that is in scope.

### User Story Dependencies

- **US1 (P1)**: none beyond Phase 2. This is the MVP.
- **US2 (P2)**: none. `gate` (T034) reads the `qa:fuzz-triage` label from US3, but works when no such issue exists.
- **US3 (P3)**: none. `fuzz` reuses the US3 `prop` suites.
- **US4 (P4)**: none. It reuses existing suites only.
- **US5 (P5)**: none.
- **US6 (P6)**: none. `gate` (T034) reads the `sql` result when present.

### Within Each Story

- Data files and pure scripts [P] come first, then the gate or orchestrator script, then the workflow job, then the validation run.
- `.github/workflows/qa.yml` and `qa-weekly.yml` are shared files. Their job tasks (T019, T033, T034, T045, T048, T054, T062, T077) are not [P] with each other.

### Parallel Opportunities

- Phase 1: T002 to T005.
- Phase 2: T012 and T013, next to T006 to T011.
- US2: T021 to T029, T024, T025, and T031 (fixtures).
- US3: T036 to T043, and T046.
- US4: T050 and T051.
- US5: T057 to T061.
- US6: T064 to T066, T070, and T072 to T074.
- Across stories: US1 to US6 can be built by different people at once, once Phase 2 is done.

---

## Parallel Example: User Story 3

```bash
# All seven property suites are separate files:
Task: "T037 tests/prop/paths_prop.py"
Task: "T038 tests/prop/netnames_prop.py"
Task: "T039 tests/prop/agent_frames_prop.py"
Task: "T040 tests/prop/mqtt_prop.py"
Task: "T041 tests/prop/hosts_csv_prop.py"
Task: "T042 tests/prop/cmdguard_prop.py"
Task: "T043 tests/prop/osc133_prop.py"
```

## Parallel Example: User Story 5

```bash
Task: "T057 tests/formal/session/"
Task: "T058 tests/formal/stepup/"
Task: "T059 tests/formal/fencing/"
Task: "T060 tests/formal/supersede/"
Task: "T061 tests/formal/shares/"
```

---

## Implementation Strategy

### MVP First (User Story 1 only)

1. Phase 1: Setup (T001 to T005).
2. Phase 2: Foundational (T006 to T013).
3. Phase 3: US1 coverage (T014 to T020).
4. **Stop and validate**: `qa / cov-py` and `qa / cov-web` red on a planted drop, green otherwise. Make them required checks (part of T080).

### Incremental Delivery

1. Setup, Foundational and US1: coverage gate live (MVP).
2. US2: passive DAST on PRs first (T021 to T027, T032, T033 with passive only), then active, authorization probes and `gate`.
3. US3: `prop` per change, then weekly `fuzz` with sealed corpus and advisories.
4. US4: weekly mutation, then the baseline after the first run.
5. US5: the `session` model end to end first, then the other four.
6. US6: rules, home map and self-test first, then the baseline, then the blocking `sql` job.
7. Polish: docs, settings, final validation.

### Notes

- [P] means different files and no dependency on an unfinished task.
- Every task creates new files only. If a task seems to need an edit to an existing file, stop and record it in `deferred-targets.json` (FR-001).
- Findings in product code are never fixed here (FR-031). They are recorded for a separate change.
- `/speckit-implement` reads `checklists/security.md` and `checklists/requirements.md` as gates. Both are currently fully checked.

## Phase 10: Convergence

- [X] T084 Add a shard filter to `scripts/quality/mutgate.py prep` (`--shard i/N`, disjoint by a stable hash of operator, source line and occurrence, inside the week's slice), and make `dump` write only the mutants its session ran or marked equivalent, so shard outputs concatenate per research R6 parallel shards (missing)
- [X] T085 Run `QA_MUT_WORKERS` (default CPU count, at most 4) independent Cosmic Ray sessions in `scripts/quality/mut.sh`, each in its own worktree with the `local` distributor, never the `http` distributor, per plan: US4 notes (missing)
- [X] T086 Stop each session's whole process tree on INT or TERM in `scripts/quality/mut.sh`, then remove every worktree and exit 143, with no Cosmic Ray process left, per FR-021, FR-047 (partial)
