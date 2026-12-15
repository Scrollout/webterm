---
description: "Tasks for SAST and SCA testing methods"
---

# Tasks: SAST and SCA testing methods

**Input**: `specs/003-sast-sca/` (plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md)

**Tests**: included. The spec requires planted findings (SC-001, SC-002, SC-006, SC-008).

**Rule for every task**: no product file changes (FR-019, SC-007). Fixtures are read from the base branch through `scripts/quality/basefile.py`.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [ ] T001 Add `bandit==1.9.4` and `pip-audit==2.10.1` with hashes and `# why:` lines to `scripts/quality/requirements.txt` (research R1, R5); regenerate with the `uv pip compile` command in the file header; confirm no other pin changes version except new transitive ones.
- [ ] T002 [P] Add `qa:sast` (`sh scripts/quality/sast.sh {{.CLI_ARGS}}`) and `qa:sca` (`sh scripts/quality/sca.sh {{.CLI_ARGS}}`) to `Taskfile.yml`; add both to `qa` before `qa:sum`.

## Phase 2: Foundational

- [ ] T003 Add methods `sast` and `sca` to `METHODS` in `scripts/quality/result.py`, labels "Source code security (SAST)" and "Dependency vulnerabilities, product (SCA)" to `LABELS` in `scripts/quality/sum.py`, and both to the method enum in `specs/001-testing-methods-upgrade/contracts/qa-result.schema.json`. Run `scripts/quality/sum_check.py`: exit 0.
- [ ] T004 [P] Add `sast` and `sca` to the release gate inputs in `scripts/quality/gate.py` (or the gate step in `.github/workflows/qa.yml`) so a `fail` in either fails the gate (FR-018).

**Checkpoint**: results for the new methods are accepted by `result.py`, `sum.py` and the gate.

---

## Phase 3: User Story 1 – SAST (P1) 🎯 MVP

**Goal**: find security bugs in `gateway/app`, `agent/`, `frontend/src`; fail on new high/medium.

**Independent test**: quickstart §1–§3.

### Tests

- [ ] T005 [P] [US1] Create `tests/fixtures/quality/sast-plants/` with one positive and one negative file per class of FR-003 (injection, path, deserialisation, crypto, secret, subprocess, xss) and per project rule; add `expected.json` with rule, file and line per positive.
- [ ] T006 [US1] Add `--self-test` to `scripts/quality/sastgate.py`: scan the plants, compare with `expected.json`, check the R2 severity mapping, a planted base-branch-only baseline entry (SC-006), a stale entry (FR-007) and an overdue entry; exit 1 on any miss.

### Implementation

- [ ] T007 [P] [US1] Write `scripts/quality/semgrep/security.yml`: the ~10 rules of research R3, each with `message` (explanation) and `metadata.fix`, `metadata.class`, `metadata.severity`.
- [ ] T008 [P] [US1] Create `tests/fixtures/quality/sast-config.json` per data-model.md "SAST config": exclude B101 and B110 with reasons; `fix` and `class` for each Bandit test id that fired on `main` (research R1) and for the FR-003 tests.
- [ ] T009 [US1] Write `scripts/quality/sastgate.py`: read Bandit and Semgrep JSON; map severity (research R2); build data-model.md `SAST finding.key` (research R4); read `sast-baseline.json` and `sast-config.json` through `basefile.py`; classify new/baselined/stale/overdue; write result `sast` with data-model.md Results metrics; write `.qa/sast/report.json` per `contracts/sast-report.schema.json` (no line, no snippet).
- [ ] T010 [US1] Write `scripts/quality/sast_html.py`: full local HTML (`.qa/sast/sast-report.html`) with file, line, snippet, rule, severity, explanation, fix, new/baselined; exit 0 without writing when `GITHUB_ACTIONS=true` (FR-016).
- [ ] T011 [US1] Write `scripts/quality/sast.sh`: run Bandit (`-r gateway/app agent/ptyd.py -f json`, excluded tests from config) and Semgrep (`--metrics=off --config scripts/quality/semgrep/security.yml gateway/app agent frontend/src --json`) into `.qa/sast/`; run `sastgate.py`, then `sast_html.py`; console shows counts only in CI. Exit 0 pass/warn, 1 fail, 2 tool missing.
- [ ] T012 [US1] Generate the first `tests/fixtures/quality/sast-baseline.json` from `main` (FR-006a): every finding, reason `pre-existing, not yet triaged`, reviewer `mariusgologan`, added today, review_by +90 days. Add `sastgate.py --write-baseline` for this.
- [ ] T013 [US1] Add a SAST leak mode to `scripts/quality/report_check.py` (or a new `sast_check.py`): run `sast.sh` with `GITHUB_ACTIONS=true` on a planted finding, then fail if any file in `.qa/sast/`, the result file or stdout holds its line number or snippet (SC-008).
- [ ] T014 [US1] Add job `sast` to `.github/workflows/qa.yml`: on PR and main, no secrets, `contents: read`, timeout 10; install QA pins; run self-test, `sast.sh`, leak check; upload `qa-result-sast` and `sast` (report.json only).

**Checkpoint**: `task qa:sast` passes or warns on `main`; planted findings fail; CI output holds no lines.

---

## Phase 4: User Story 2 – SCA (P1)

**Goal**: find vulnerable shipped dependencies; fail on critical/high with a fix.

**Independent test**: quickstart §4.

### Tests

- [ ] T015 [P] [US2] Create `tests/fixtures/quality/sca-selftest/` with synthetic pip-audit, npm audit and Trivy JSON: a high pip advisory with a fix, a medium npm advisory, a critical image advisory without a fix, a suppressed one, an expired suppression; add `expected.json`.
- [ ] T016 [US2] Add `--self-test` to `scripts/quality/scagate.py` using T015 fixtures and an offline OSV stub; check FR-011 statuses, FR-012 suppressions and FR-013 "not measured".

### Implementation

- [ ] T017 [P] [US2] Create `tests/fixtures/quality/sca-suppressions.json` (`[]`) and reuse the checks of `deps_report.suppressions()` (spec 002 FR-020), extended to ecosystems `npm` and `image`.
- [ ] T018 [US2] Write `scripts/quality/scagate.py`: parse the three scan outputs into data-model.md `SCA finding`; fetch severity from OSV for pip ids (research R5, cache per run, fail-safe `unknown`); apply suppressions through `basefile.py`; write result `sca` with data-model.md Results metrics; write `.qa/sca/report.json` per `contracts/sca-report.schema.json` and `.qa/sca/sca-report.html` (plain).
- [ ] T019 [US2] Write `scripts/quality/sca.sh`: `pip-audit --no-deps -r gateway/requirements.lock --format json`; `npm audit --omit=dev --json` in `frontend/`; if `QA_SCA_IMAGE=1` or an `image-id.txt` exists, Trivy (digest from `qa-weekly.yml`) on that image; mark each scan ok/not_measured/not_run; run `scagate.py`.
- [ ] T020 [US2] Add job `sca` to `.github/workflows/qa.yml` (PR and main, lock files, no secrets, timeout 10); upload `qa-result-sca` and add `.qa/sca/` to the `security-scan` artifact.
- [ ] T021 [US2] Add the image scan step to the `dast` job in `.github/workflows/qa.yml` on main and tags (reuse the built image), and to `.github/workflows/qa-weekly.yml`; switch the weekly pip-audit install to the hashed QA pins.

**Checkpoint**: `task qa:sca` lists advisories; planted cases give the right status.

---

## Phase 5: User Story 3 – Report (P2)

**Goal**: both methods in the QA report and in "Findings to fix".

**Independent test**: quickstart §5.

- [ ] T022 [US3] Add `sec_sast` (table "Findings by rule and file": rule, class, severity, file, new, baselined) and `sec_sca` (table "Vulnerable packages": severity, ecosystem, package, version, advisory, fixed in, suppressed) to `scripts/quality/report.py`; add both detail files to the `report` job downloads in `.github/workflows/qa.yml`.
- [ ] T023 [US3] Add findings rows from both methods to `build_findings` in `scripts/quality/report.py` per data-model.md "Findings report rows" (`C-nn`, `S-nn`), after the reviewed fixture rows.
- [ ] T024 [US3] Extend `tests/fixtures/quality/report-selftest/` and `report_check.py` with `sast` and `sca` detail files and leak plants; run `report.py --self-test` and `report_check.py`: exit 0.

---

## Phase 6: Polish

- [ ] T025 [P] Document both methods in `docs/QUALITY.md` ("The methods") and `scripts/quality/README.md`.
- [ ] T026 Run quickstart §1–§6 locally; record results in `specs/003-sast-sca/checklists/run-log.md` (times for SC-003, plant results, scope check).
- [ ] T027 Lint: ruff F, shellcheck, actionlint on changed files.

---

## Dependencies

- Phase 1 → Phase 2 → US1, US2 (independent of each other) → US3 → Polish.
- T009 before T010–T013; T012 after T011 works on `main`.
- T018 before T019–T021.

## Parallel examples

- US1: T005, T007, T008 together.
- US2: T015, T017 together.
- US1 and US2 can run side by side after Phase 2.

## Implementation strategy

- MVP = Phases 1–3 (SAST). Then US2 (SCA), then US3 (report).
- Push once at the end: one CI run.
