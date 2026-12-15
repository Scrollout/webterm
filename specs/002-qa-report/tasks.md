# Tasks: QA report

**Input**: Design documents from `specs/002-qa-report/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: requested by the spec: the self-test and the leak check (FR-016), the figure cross-check (SC-003). They come before the code they check in each phase.

**Product code**: none changes (spec FR-001). Every task touches `scripts/quality/`, `tests/fixtures/quality/`, `.github/workflows/qa*.yml`, `Taskfile.yml`, docs or specs only.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task).
- **[Story]**: US1, US2, US3 from spec.md.

---

## Phase 1: Setup

**Purpose**: entry point and synthetic inputs.

- [X] T001 Add the task `qa:report` to `Taskfile.yml`: `sh scripts/quality/report.sh {{.CLI_ARGS}}`, desc "Build the QA report from .qa/". Add it as the last step of `qa`, after `qa:sum`.
- [X] T002 [P] Create `tests/fixtures/quality/report-selftest/`, synthetic only: one `qa-result-<method>.json` per method of `qa` and `qa-weekly`, and one detail file per method in the formats of `data-model.md` Detail files (coverage report, prop report, mutation report with 3 survivors, formal report with one failing model, SQL sites, owners, config). Add `expected.json` with the section titles, row counts and "and N more" totals the self-test must find.

---

## Phase 2: Foundational (blocks every story)

**Purpose**: the builder core, its safety checks and the result method `deps`.

- [X] T003 Add the method `deps` to `METHODS` in `scripts/quality/result.py`, the label "Dependency vulnerabilities" to `LABELS` in `scripts/quality/sum.py`, and `deps` to the `method` enum in `specs/001-testing-methods-upgrade/contracts/qa-result.schema.json` (plan Complexity Tracking #1). Run `scripts/quality/sum_check.py`: exit 0.
- [X] T004 Create `scripts/quality/report.py` core (standard library only):
  - load every `.qa/qa-result-*.json` through `result.py` validation; an invalid result becomes an overview row with status `skip` and headline "invalid result";
  - build the report data object of `data-model.md` Report data: `Report data.v`, `Report data.workflow`, `Report data.run`, `Report data.status` (worst non-skip status), `Report data.overview` (in `result.METHODS` order, labels from `sum.LABELS`), `Report data.sections`, `Report data.compare`, `Report data.withheld`;
  - a section whose detail file is missing or malformed gets `available: false` and a `reason` (`data-model.md` Report data.sections);
  - options: `--dir .qa`, `--workflow qa|qa-weekly`, `--out .qa/report`.
- [X] T005 Add the allowlist validator to `scripts/quality/report.py` (research R3): check the data object against `contracts/report-data.schema.json` with a small standard-library checker for the keywords the schema uses (`type`, `enum`, `const`, `pattern`, `maxLength`, `required`, `additionalProperties`, `items`, `oneOf`, `$ref`); run the secret patterns of `result.py` on every string; replace a refused value with `[withheld]` and count it in `data-model.md` Report data.withheld. Exit 1 when the count is above 0, before writing any file.
- [X] T006 Add the renderers to `scripts/quality/report.py` per `contracts/report-layout.md`: `report.md`, `report.html` (one file, inline CSS, no script, link or image, `lang="en"`, `<caption>`, `<th scope="col">`, status as icon plus word), `report.json` (the validated data), and `comment.md` per `contracts/pr-comment.md` (marker first line, ≤ 65 000 characters, cut whole tables only). Tables apply `data-model.md` Report data.tables `total` and `shown` with the "Limits and order" table.
- [X] T007 [P] Create `scripts/quality/report_check.py`, the leak check (spec FR-016): copy `report-selftest/` to a temp folder; plant secret-like strings (the `sum_check.py` set), a URL with a query string, a diff hunk, a Python stack trace and a TLC trace into every string field of every input; build the report; exit 1 if any planted value appears in `report.md`, `report.html`, `report.json` or `comment.md`. Print counts only.
- [X] T008 Add `--self-test` to `scripts/quality/report.py`: build `report-selftest/` and compare section titles, row counts and totals with `expected.json`; exit 1 on a difference.
- [X] T009 Create `scripts/quality/report.sh`: run `report.py --dir .qa`, then `report_check.py`; exit 2 if Python is missing. Print the four output paths and sizes, and counts only (spec FR-017).

**Checkpoint**: `task qa:report` builds a report with the overview only, from local results; the self-test and the leak check pass.

---

## Phase 3: User Story 1 - One report per change run (Priority: P1) 🎯 MVP

**Goal**: every `qa` run uploads `qa-report` with the overview and a section per method; same-repo PRs get one comment.

**Independent Test**: quickstart §1, §2, §3, §5. The figures match each method's result (SC-003).

### Tests for User Story 1

- [X] T010 [P] [US1] Extend `tests/fixtures/quality/report-selftest/expected.json` with the US1 sections: coverage, property tests, formal, DAST, SQL, ownership, configuration, release gate.
- [X] T011 [US1] Add `--cross-check DIR` to `scripts/quality/report.py`: compare every overview figure and every section total with its `qa-result-*.json` and detail file; exit 1 on a difference (SC-003).

### Implementation for User Story 1

- [X] T012 [P] [US1] Extend `scripts/quality/covgate.py` to write `.qa/cov/report-py.json` and `.qa/cov/web/report-web.json` (one per job, so the artifacts do not collide) in the shape of `data-model.md` Detail files (coverage row): areas with baseline, the 20 largest per-file drops versus `coverage-baseline.json`, the 10 least-covered security-relevant modules, using its existing `report_files` and `security_modules`. Add the file to the `coverage-backend` upload in `.github/workflows/qa.yml`.
- [X] T013 [P] [US1] In `.github/workflows/qa.yml`, job `prop`: upload `.qa/prop/report.json` only, as plain artifact `prop-report` (14 days, `include-hidden-files: true`). Never the per-suite files (research R1).
- [X] T014 [US1] Add the US1 section builders to `scripts/quality/report.py` per `data-model.md` Detail files and "Limits and order": coverage (both areas, agent "not gated"), property tests (suites, known findings with deferred target and review date, new findings by suite and property), formal (states, depth, invariants; a failing model shows invariant and trace length only), DAST (severity counts and coverage figures only, spec FR-013), SQL (per file), ownership (per table and module), configuration (reads and undocumented variables), release gate (each condition).
- [X] T015 [US1] Add the comparison to `scripts/quality/report.py` and create `scripts/quality/report_fetch.sh` (research R5): find the latest successful run of the same workflow on `main`, excluding the current run (`gh run list ... --status success`); download only its `qa-report` into `.qa/report-main/`; fill `data-model.md` Report data.overview `delta_main` and Comparison keyed `{added, removed}` counts; set `data-model.md` Report data.compare `reason` when none is found or it is expired or malformed.
- [X] T016 [US1] Add the job `report` to `.github/workflows/qa.yml` (research R4, R7): name "Quality report", `needs:` every method job and `gate` (skipped jobs, e.g. `gate` on PRs, are expected), `if: always()`, `permissions: contents: read, actions: read, issues: read`, `timeout-minutes: 5`, checkout with `persist-credentials: false`, setup-python 3.12, download every `qa-result-*` and detail artifact of this run into `.qa/`, `report_fetch.sh`, `report.sh`, `report.py --cross-check .qa`, upload `.qa/report/` as `qa-report` (14 days). Every step prints progress and counts only (spec FR-017). No secret. Not added to `sum` needs, not a required check.
- [X] T017 [US1] Add the job `report-comment` to `.github/workflows/qa.yml` per `contracts/pr-comment.md`: `needs: report`, `if:` pull request from this repository, `permissions: pull-requests: write` only, no checkout, one inline `gh api` step that updates the comment whose body starts with `<!-- qa-report -->` and whose author is `github-actions[bot]`, else creates one. Log "comment created|updated" and the size only.
- [X] T018 [US1] Add one line under the table in `scripts/quality/sum.py`: "Full report: artifact `qa-report`" (plus "and the PR comment" on same-repo PRs). Update `specs/001-testing-methods-upgrade/contracts/summary.md` ("at most 15 lines, plus this line"). Run `sum_check.py`.
- [X] T019 [US1] Run quickstart §1–§3 locally and record times and sizes in `specs/002-qa-report/checklists/run-log.md`.

**Checkpoint**: a PR from this repository shows "Quality report" green, artifact `qa-report`, one comment; a second push updates it (SC-008).

---

## Phase 4: User Story 2 - One report per weekly run (Priority: P2)

**Goal**: `qa-weekly` uploads its own report; each `qa` report shows the "Latest weekly run" block.

**Independent Test**: quickstart §6: a manual `qa-weekly` on `main` has mutation, fuzz, deep formal and dependency sections; the next `qa` report shows the weekly block.

### Tests for User Story 2

- [X] T020 [P] [US2] Extend `tests/fixtures/quality/report-selftest/expected.json` and inputs with the weekly sections (fuzz, mutation, deep formal, deps) and a weekly `report.json` for the block.

### Implementation for User Story 2

- [X] T021 [P] [US2] Create `scripts/quality/deps_report.py` (standard library): read `pip-audit --format json`, `npm audit --json` and Trivy `--format json` outputs; write `.qa/deps/report.json` per `data-model.md` Detail files (deps row) and result `deps` (status `fail` on high or critical, metrics by severity). Change the `deps` job in `.github/workflows/qa-weekly.yml` to write those JSON outputs, run the script, and upload `deps` and `qa-result-deps` (14 days). The job keeps its exit code rule.
- [X] T022 [US2] Add the weekly section builders to `scripts/quality/report.py`: fuzz (result counts and open `qa:fuzz-triage` issue numbers only, spec FR-013), mutation (per module figures; survivors as `file:line operator`, grouped by file; read `.qa/mut/report.json` only, never `*.jsonl`), deep formal (as formal), deps (count by severity, package, version, fixed version).
- [X] T023 [US2] Add the job `report` to `.github/workflows/qa-weekly.yml`, as T016 (same permissions, including `issues: read` for the fuzz section; counts-only logs) with `--workflow qa-weekly`, `needs:` deps, fuzz, triage-audit, mut, formal-deep. No comment job.
- [X] T024 [US2] Add the "Latest weekly run" block to `scripts/quality/report.py` and `report_fetch.sh` (spec FR-008): in `qa` only, download the latest successful `qa-weekly` `qa-report` on `main`, fill `data-model.md` Report data.weekly from its `report.json` overview, set `data-model.md` Report data.weekly.stale when older than 8 days, and show "No weekly report available" when none.

- [X] T032 [US2] Add reviewed dependency-scan suppressions (spec FR-020): create `tests/fixtures/quality/deps-suppressions.json` (ecosystem, package, id, aliases, reason, reviewer, added, review_by); add `--pip-ignore-args` to `scripts/quality/deps_report.py` (reads the fixture through `basefile.py`, refuses malformed entries, skips expired ones); pass its output to pip-audit in `.github/workflows/qa-weekly.yml`; record applied entries as `data-model.md` Detail files `suppressed[]` and metric `suppressed`; add a "Suppressed advisories" table to the `deps` section and the fixture to the debt files in `scripts/quality/report.py`.

- [X] T033 [US1] Plain-language findings (spec FR-021): add `priority`, `kind`, `problem`, `fix` to every entry of `tests/fixtures/quality/deferred-targets.json`; add `build_findings`, `verdict` and the glossary to `scripts/quality/report.py`; render Summary and "What needs fixing" first in report.md, report.html and comment.md; add optional `findings` to `contracts/report-data.schema.json`.

**Checkpoint**: the weekly run uploads `qa-report`; the next PR report shows the weekly block.

---

## Phase 5: User Story 3 - Debt view (Priority: P3)

**Goal**: every report ends with deferred targets, baseline files and overdue reviews, with ages.

**Independent Test**: quickstart §1 on a full checkout: the debt section lists every entry of `deferred-targets.json`, each baseline file's entry count, and ages that match `git log`.

### Tests for User Story 3

- [X] T025 [P] [US3] Add a small git repository fixture builder to the self-test in `scripts/quality/report.py`: create a temp repo with two commits that add fixture entries on known dates; check `data-model.md` Debt entry.age_days and Debt entry.overdue against them.

### Implementation for User Story 3

- [X] T026 [US3] Add the debt section to `scripts/quality/report.py` (research R6): read `deferred-targets.json` and every baseline, suppression and equivalents file under `tests/fixtures/quality/` through `basefile.py`; key entries per research R6; fill `data-model.md` Debt entry.source, Debt entry.key (per research R6), Debt entry.method and Debt entry.reason; compute `data-model.md` Debt entry.age_days from one `git log -p --reverse` pass per file (`null` → "unknown" without history), Debt entry.overdue from `data-model.md` Debt entry.review_by, and per-file `entries`, `stale` (from this run's results) and `oldest_days` (`data-model.md` Report data.debt).
- [X] T027 [US3] Set `fetch-depth: 0` on the checkout of both `report` jobs in `.github/workflows/qa.yml` and `.github/workflows/qa-weekly.yml`. Confirm the job still ends within 3 minutes.

**Checkpoint**: the debt section is complete on CI; ages are numbers, not "unknown".

---

## Phase 6: Polish & Cross-Cutting

- [X] T028 [P] Add a "QA report" section to `scripts/quality/README.md`: inputs, outputs, options, the allowlist and the leak check.
- [ ] T029 After `001-testing-methods-polish` merges (research O1): add "Reading the report" to `docs/QUALITY.md`: where to find it, what each section means, the change columns, the debt ages.
- [X] T030 Run `actionlint` on both workflows, `shellcheck -s sh` on `report.sh` and `report_fetch.sh`, `ruff check --select F` on the new Python files, and the spec 001 scope guard (quickstart §0): all clean.
- [ ] T031 Run quickstart §5–§6 in CI and record in `specs/002-qa-report/checklists/run-log.md`: report job time (SC-005), artifact size, comment behaviour on a second push (SC-008), the summary line count (SC-006), the cross-check on 3 runs (SC-003), and the per-change CI time against spec 001 SC-008 (SC-007), a check that the report job log holds counts only (FR-017), and a timed walkthrough: from opening the report, find the files behind one `warn` and one `fail` (planted on a scratch PR) in under 2 minutes each (SC-002).

---

## Dependencies & Execution Order

### Phase dependencies

- **Setup (1)** → **Foundational (2)** → **US1 (3)** → **US2 (4)** and **US3 (5)** → **Polish (6)**.
- US2 and US3 depend on Phase 2 and on T016 (the `report` job pattern). They are independent of each other.

### Within each story

- Test fixture and check tasks first (T010, T011; T020; T025), then section builders, then workflow jobs, then the run.
- `scripts/quality/report.py` is one file: T004–T006, T008, T011, T014, T015, T022, T024, T026 are sequential.
- `.github/workflows/qa.yml` is shared: T012 (upload line), T013, T016, T017, T027 are sequential.

### Parallel opportunities

- T002 with T001.
- T007 (`report_check.py`) with T005–T006 once T004 exists.
- T010, T012, T013 together (fixtures, `covgate.py`, prop upload).
- T020, T021 together (fixtures, `deps_report.py`).
- T028 any time after T009.

## Parallel Example: User Story 1

```text
T010 expected.json for US1 sections        (tests/fixtures/quality/report-selftest/)
T012 covgate.py writes .qa/cov/report-*.json (scripts/quality/covgate.py)
T013 prop job uploads prop-report           (.github/workflows/qa.yml)
```

## Implementation Strategy

### MVP first (US1)

1. Phases 1 and 2: the builder, the validator, the leak check, the self-test.
2. Phase 3: US1 sections, comparison, the `report` job, then the comment job.
3. **Stop and validate** on a PR: quickstart §5. This alone answers "what needs attention?" for every change.

### Incremental delivery

- US2 adds the weekly report and the weekly block. US3 adds the debt view. Each lands in its own PR after US1, like the stories of spec 001.

## Notes

- A section never prints a field outside `contracts/report-data.schema.json`. When a method gains a field, extend the schema in the same PR.
- Detail files that hold unsafe data (`*.jsonl`, per-suite prop files, TLC logs, `crashes.json`, `semgrep.json`) are never inputs.
- Commit after each task or logical group; never commit to `main`.
