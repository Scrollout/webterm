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

- [X] T001 Add `bandit==1.9.4` and `pip-audit==2.10.1` with hashes and `# why:` lines to `scripts/quality/requirements.txt` (research R1, R5); regenerate with the `uv pip compile` command in the file header; confirm no other pin changes version except new transitive ones.
- [X] T002 [P] Add `qa:sast` (`sh scripts/quality/sast.sh {{.CLI_ARGS}}`) and `qa:sca` (`sh scripts/quality/sca.sh {{.CLI_ARGS}}`) to `Taskfile.yml`; add both to `qa` before `qa:sum`.

## Phase 2: Foundational

- [X] T003 Add methods `sast` and `sca` to `METHODS` in `scripts/quality/result.py`, labels "Source code security (SAST)" and "Dependency vulnerabilities, product (SCA)" to `LABELS` in `scripts/quality/sum.py`, and both to the method enum in `specs/001-testing-methods-upgrade/contracts/qa-result.schema.json` and in `$defs.method` of `specs/002-qa-report/contracts/report-data.schema.json`. Place `sast` and `sca` before `formal` in `METHODS`, so the 15-line summary shows them before it folds rows. Run `scripts/quality/sum_check.py` and `scripts/quality/report.py --self-test`: exit 0.
- [X] T004 [P] In `scripts/quality/gate.py`, add fail reasons "sast fail" and "sca fail" when either result is `fail` (missing = no reason, as for `sql`); update the docstring. In `.github/workflows/qa.yml`, change the `gate` job to `needs: [dast, sast, sca]` (FR-018). *Done: `needs: [dast, sast, sca]`.*

**Checkpoint**: results for the new methods are accepted by `result.py`, `sum.py` and the gate.

---

## Phase 3: User Story 1 – SAST (P1) 🎯 MVP

**Goal**: find security bugs in `gateway/app`, `agent/`, `frontend/src`; fail on new high/medium.

**Independent test**: quickstart §1–§3.

### Tests

- [X] T005 [P] [US1] Create `tests/fixtures/quality/sast-plants/`, laid out as `gateway/app/`, `agent/` and `frontend/src/` so `QA_SAST_ROOT` can point at it, with one positive and one negative file per class of FR-003 (injection, path, deserialisation, crypto, secret, subprocess, xss) and per project rule; add `expected.json` with rule, file and line per positive.
- [X] T006 [US1] Add `--self-test` to `scripts/quality/sastgate.py`: scan the plants by running the scanners with `QA_SAST_ROOT=tests/fixtures/quality/sast-plants` (layout `gateway/app/`, `agent/`, `frontend/src/` inside), compare with `expected.json`, check the R2 severity mapping, a planted base-branch-only baseline entry (SC-006), a stale entry (FR-007) and an overdue entry; exit 1 on any miss.

### Implementation

- [X] T007 [P] [US1] Write `scripts/quality/semgrep/security.yml`: the ~12 rules of research R3, including the 2 frontend rules for secret-like literals and `Math.random` used for tokens or ids (FR-003), each with `message` (explanation) and `metadata.fix`, `metadata.class`, `metadata.severity`.
- [X] T008 [P] [US1] Create `tests/fixtures/quality/sast-config.json` per data-model.md "SAST config": exclude B101 and B110 with reasons; `exclude_paths` `frontend/src/**/*.test.ts`, `frontend/src/**/*.test.tsx` and `frontend/src/**/__tests__/**` with reason "tests are outside FR-002"; `fix` and `class` for each Bandit test id that fired on `main` (research R1) and for the FR-003 tests.
- [X] T009 [US1] Write `scripts/quality/sastgate.py`: read Bandit and Semgrep JSON; map severity (research R2); build data-model.md `SAST finding.key` (research R4); read `sast-baseline.json` and `sast-config.json` through `basefile.py`; classify new/baselined/stale/overdue; write result `sast` with data-model.md Results metrics; write `.qa/sast/report.json` per `contracts/sast-report.schema.json` (no line, no snippet).
- [X] T010 [US1] Write `scripts/quality/sast_html.py`: full local HTML (`.qa/sast/sast-report.html`) with file, line, snippet, rule, severity, explanation, fix, new/baselined; exit 0 without writing when `GITHUB_ACTIONS=true` (FR-016).
- [X] T011 [US1] Write `scripts/quality/sast.sh`: run Bandit (`-r gateway/app agent/ptyd.py -f json`, excluded tests from config) and Semgrep (`--metrics=off --config scripts/quality/semgrep/security.yml gateway/app agent frontend/src --json`) into `.qa/sast/`, passing `exclude_paths` from `sast-config.json` to both tools (Bandit `-x`, Semgrep `--exclude`); run `sastgate.py`, then `sast_html.py`; console shows counts only in CI. Accept `QA_SAST_ROOT` (default: repository root): the scanned paths are taken relative to it, so tests can point the scan at planted files without touching product code. Exit 0 pass/warn, 1 fail, 2 tool missing.
- [X] T012 [US1] Generate the first `tests/fixtures/quality/sast-baseline.json` from `main` (FR-006a): every finding, reason `pre-existing, not yet triaged`, reviewer `mariusgologan`, added today, review_by +90 days. Add `sastgate.py --write-baseline` for this.
- [X] T013 [US1] Write `scripts/quality/sast_check.py`: copy one plant into a temp root, run `sast.sh` with `GITHUB_ACTIONS=true QA_SAST_ROOT=<temp>`, then fail if any file in `.qa/sast/`, the result file or stdout holds its line number or snippet (SC-008).
- [X] T014 [US1] Add job `sast` to `.github/workflows/qa.yml`: on PR and main, no secrets, `contents: read`, timeout 10; install QA pins; run self-test, `sast.sh`, leak check; upload `qa-result-sast` and `sast` (report.json only).

**Checkpoint**: `task qa:sast` passes or warns on `main`; planted findings fail; CI output holds no lines.

---

## Phase 4: User Story 2 – SCA (P1)

**Goal**: find vulnerable shipped dependencies; fail on critical/high with a fix.

**Independent test**: quickstart §4.

### Tests

- [X] T015 [P] [US2] Create `tests/fixtures/quality/sca-selftest/` with synthetic pip-audit, npm audit and Trivy JSON: a high pip advisory with a fix, a medium npm advisory, a critical image advisory without a fix, a suppressed one, an expired suppression; add `expected.json`.
- [X] T016 [US2] Add `--self-test` to `scripts/quality/scagate.py` using T015 fixtures and an offline OSV stub; check FR-011 statuses, FR-012 suppressions and FR-013 "not measured".

### Implementation

- [X] T017 [P] [US2] Create `tests/fixtures/quality/sca-suppressions.json` (`[]`). Refactor `deps_report.suppressions()` so the allowed ecosystems and id patterns are parameters (spec 002 behaviour unchanged); SCA calls it with ecosystems `pip`, `npm`, `image` and ids CVE, GHSA, PYSEC plus distribution ids (`DSA-`, `DLA-`, `USN-`, `ALAS-`, `RHSA-`).
- [X] T018 [US2] Write `scripts/quality/scagate.py`: parse the three scan outputs into data-model.md `SCA finding`; fetch severity from OSV for pip ids (research R5, cache per run, fail-safe `unknown`); apply suppressions through `basefile.py`; write result `sca` with data-model.md Results metrics; write `.qa/sca/report.json` per `contracts/sca-report.schema.json` and `.qa/sca/sca-report.html` (plain).
- [X] T019 [US2] Write `scripts/quality/sca.sh`: `pip-audit --no-deps -r gateway/requirements.lock --format json`; `npm audit --omit=dev --json` in `frontend/`; if `QA_SCA_IMAGE=1`, build the product image from this checkout (`docker build`, same command as `dast.sh`) and scan it with Trivy (digest from `qa-weekly.yml`, `--scanners vuln --format json`); mark each scan ok/not_measured/not_run; run `scagate.py` once over all outputs, so image findings are in the one `sca` result (FR-009, FR-011).
- [X] T020 [US2] Add job `sca` to `.github/workflows/qa.yml`: on PR and main, no secrets, timeout 15; set `QA_SCA_IMAGE=1` on `main` and `v*` tags only (FR-015); upload `qa-result-sca` and a separate artifact `sca-report` (`.qa/sca/report.json`, `.qa/sca/sca-report.html`; 30 days). Do not reuse the name `security-scan`: the `dast` job uploads it.
- [X] T021 [US2] Add job `sca` to `.github/workflows/qa-weekly.yml` with `QA_SCA_IMAGE=1` (same steps as T020); switch the weekly pip-audit install to the hashed QA pins. The `dast` job does not scan the image.

**Checkpoint**: `task qa:sca` lists advisories; planted cases give the right status.

---

## Phase 5: User Story 3 – Report (P2)

**Goal**: both methods in the QA report and in "Findings to fix".

**Independent test**: quickstart §5.

- [X] T022 [US3] Add `sec_sast` (table "Findings by rule and file": rule, class, severity, file, new, baselined) and `sec_sca` (table "Vulnerable packages": severity, ecosystem, package, version, advisory, fixed in, suppressed) to `scripts/quality/report.py`; in `.github/workflows/qa.yml`, add `sast` and `sca` to `needs` of the `report` and `sum` jobs, and download `sast` and `sca-report` into `.qa/sast/` and `.qa/sca/` in the `report` job. *`sast` and `sca` are already in `needs` of `report` and `sum` (T014, T020); T022 adds the downloads.*
- [X] T023 [US3] Add findings rows from both methods to `build_findings` in `scripts/quality/report.py` per data-model.md "Findings report rows" (`C-nn`, `S-nn`), after the reviewed fixture rows. Widen the ID rule in `build_findings` from `^[FGD]-\d{2}$` to `^[FGDCS]-\d{2}$`, and number generated rows in a stable order (severity, then rule, then file).
- [X] T024 [US3] Extend `tests/fixtures/quality/report-selftest/` and `report_check.py` with `sast` and `sca` detail files and leak plants; run `report.py --self-test` and `report_check.py`: exit 0.

---

## Phase 6: Polish

- [X] T025 [P] Document both methods in `docs/QUALITY.md` ("The methods") and `scripts/quality/README.md`.
- [X] T026 Run quickstart §1–§6 locally; record results in `specs/003-sast-sca/checklists/run-log.md` (times for SC-003, plant results, scope check). Record the image build and scan time of `QA_SCA_IMAGE=1`; if it is above 10 minutes, raise the `sca` job timeout in T020 and T021 to build time + 5 minutes.
- [X] T027 Lint: ruff F, shellcheck, actionlint on changed files.
- [X] T028 [P] Amend `.specify/memory/constitution.md` to 3.0.1 (PATCH, wording): reword the last bullet of Principle IV so it names `task qa:sca` and the release gate instead of "no CI job enforces it"; add a Sync Impact Report.

## Phase 7: Build tools (clarification 2026-12-15, FR-009a)

- [X] T029 [US2] In `scripts/quality/sca.sh`, also run `npm audit --json` (dev included) into `npm-all.json`; in `scripts/quality/scagate.py`, report advisories only found there as ecosystem `npm-dev` (data-model.md `SCA finding.ecosystem`), warn-only, counted in `build_tools`/`build_tools_high`; add a self-test case; accept `npm-dev` suppressions.
- [X] T030 [US3] Label `npm-dev` rows "build tool" in `scripts/quality/report.py` (section and `S-nn` rows, one priority level lower) and document the scan in `docs/QUALITY.md` and `scripts/quality/README.md`.

## Phase 8: Upstream image and summary (clarification 2026-12-15, FR-009b, FR-021a)

- [X] T031 [US2] In `scripts/quality/sca.sh`, scan the published upstream image with Trivy when no image is built; in `scripts/quality/scagate.py`, set scan state `upstream`, metric `image_upstream`, never block on it; self-test cases for both image sources.
- [X] T032 [US3] Add `scripts/quality/glance.py` (aggregate block in the run summary) to the `report` jobs of `qa.yml` and `qa-weekly.yml`; cover it in `scripts/quality/sum_check.py`.

**Note (analyze D1)**: `security-scan.yml` and the release pip-audit in `docker-publish.yml` repeat part of SCA. They stay (spec Assumptions). After SCA has run green on `main`, retiring `security-scan.yml` saves runner time; that is a separate change.

---

## Dependencies

- Phase 1 → Phase 2 → US1, US2 (independent of each other) → US3 → Polish.
- T009 before T010–T013; T012 after T011 works on `main`.
- T018 before T019–T021. T021 reuses T019 and T020.

## Parallel examples

- US1: T005, T007, T008 together.
- US2: T015, T017 together.
- US1 and US2 can run side by side after Phase 2.

## Implementation strategy

- MVP = Phases 1–3 (SAST). Then US2 (SCA), then US3 (report).
- Push once at the end: one CI run.
