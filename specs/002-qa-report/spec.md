# Feature Specification: QA report

**Feature Branch**: `002-qa-report`

**Created**: 2026-12-15

**Status**: Draft

**Input**: User description: "QA report: one comprehensive, public-safe report per CI run. A new job in the qa and qa-weekly workflows merges every method's result file and plain artifact (coverage, property tests, fuzzing counts, mutation, formal models, DAST, SQL placement, table ownership, configuration home, release gate) into one report, published as an HTML and Markdown artifact. Sections: an overview of status per method with the change versus the baseline; per-method detail such as top files by coverage drop and least-covered security modules, property suites and known findings, mutation score per module with surviving mutants by file and line, formal model states and invariants, DAST findings counted by severity and rule, SQL sites per file and foreign writes per table, configuration reads; and the open deferred targets and baseline entries with their age. Public-safe only: counts, file paths, line numbers and rule names; no payloads, fuzz inputs, request bodies, mutant diffs or exploit detail; sealed data stays sealed. The run-page summary stays short (one table, at most 15 lines) and links to the report artifact. Builds on spec 001 (testing methods upgrade): reuses result.py, sum.py and the existing artifacts; must not change product code."

## Context

Spec 001 delivered 12 QA methods. Each run shows one summary table of at most 15 lines, with counts only.
The detail is spread over one artifact per job, in different formats (JSON, JSONL, TLC logs).
To answer "what needs attention?", a maintainer opens up to 8 artifacts and reads raw files.
This feature adds one readable report per run. It does not add a check, change a gate, or change product code.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One report per change run (Priority: P1)

A maintainer opens a `qa` run (PR, push to `main`, tag or manual).
They download one report artifact and open it in a browser or a Markdown viewer.
The report starts with an overview: one row per method, its status, its headline and its change versus the baseline.
Below it, one section per method shows the detail that explains the status, e.g. the 20 files with the largest coverage drop, or the SQL sites per file.

**Why this priority**: the per-change run is the one maintainers read most. It holds most of the methods (coverage, property tests, formal models, DAST, SQL, ownership, configuration, gate).

**Independent Test**: run the `qa` workflow on a PR. Download the report artifact. Confirm it has the overview and one section for each method that ran, and that each number matches the method's own artifact.

**Acceptance Scenarios**:

1. **Given** a `qa` run where every method job ends, **When** the maintainer opens the report, **Then** the overview lists every method of the run with status, headline and change versus the baseline, in the same order as the run-page summary.
2. **Given** a method with a `warn` or `fail` status, **When** the maintainer reads its section, **Then** the section names the files, lines, tables or models that cause the status, e.g. "gateway/app/api.py: 51 foreign writes".
3. **Given** a method job that failed before it wrote a result, **When** the report is built, **Then** its section says "no result" and names the job, and the other sections are complete.
4. **Given** a PR from a branch of this repository, **When** the run ends, **Then** the PR has one report comment, and a later push updates that comment instead of adding a new one.
5. **Given** the run-page summary, **When** the maintainer reads it, **Then** it is still one table of at most 15 lines, plus one line that names the report artifact.

---

### User Story 2 - One report per weekly run (Priority: P2)

A maintainer opens a `qa-weekly` run.
The report covers fuzzing (counts only), mutation testing (score per module, surviving mutants by file and line), the deep formal models and the dependency scan.

**Why this priority**: the weekly run holds the slowest methods. Mutation survivors are the largest list to triage (SC-006 of spec 001), and today they exist only as raw JSONL.

**Independent Test**: run `qa-weekly` manually on `main`. Confirm the report lists each mutated module with its score, its change versus the baseline and its surviving mutants by file, line and operator.

**Acceptance Scenarios**:

1. **Given** a weekly run with surviving mutants, **When** the maintainer reads the mutation section, **Then** each survivor shows module, file, line and operator, grouped by file, and no mutant diff.
2. **Given** a weekly run where fuzzing finds a crash, **When** the maintainer reads the fuzz section, **Then** it shows only the counts (suites run, crashes, open triage issues) and the opaque triage issue number, never the suite, handler or input.

---

### User Story 3 - Debt view: deferred targets and baselines (Priority: P3)

A maintainer wants to know what the QA methods know about but have not fixed.
The report lists the open deferred targets by method, and the baseline entries per baseline file, with the age of each.

**Why this priority**: findings are recorded, not fixed, in this project (spec 001, FR-031). Without a view of their age, old debt stays invisible.

**Independent Test**: open the report of any run. Confirm the debt section lists every entry of `deferred-targets.json` and the entry count of each baseline file, and that ages match the history of the base branch.

**Acceptance Scenarios**:

1. **Given** the deferred targets on the base branch, **When** the report is built, **Then** the debt section lists each target with method, target, reason and age in days.
2. **Given** a baseline file, **When** the report is built, **Then** the debt section shows its entry count, its stale count from this run, and the age of its oldest entry.
3. **Given** a known finding with a review date in the past, **When** the report is built, **Then** the finding is marked "review overdue".

---

### Edge Cases

- **A method does not run in this workflow** (e.g. mutation in `qa`): it has no section in that report. A `qa` report shows it in the "Latest weekly run" block (FR-008).
- **No successful weekly run within 14 days**: the "Latest weekly run" block says "no weekly report available" and gives the date of the last weekly run it knows, if any.
- **A method is skipped** (e.g. the release gate on a PR): its row shows "skipped", and it has no section.
- **An artifact is missing or malformed**: the section shows "detail not available" and the reason, e.g. "artifact `sql` missing". The report is still built.
- **A result is sealed** (active DAST, fuzz corpus): the section shows the counts from the result only, plus "detail sealed".
- **Fork PR**: the passive DAST has counts only and no artifact (spec 001, FR-046). The DAST section shows counts only.
- **A list is very long** (e.g. 189 foreign writes, 111 baselined SQL sites): each list shows its top entries in a fixed order, then "and N more". The full list stays in the method's own artifact.
- **A text field in an input holds a secret-like value**: the report refuses it and shows "[withheld]". The leak check (FR-016) fails the report job.
- **No `main` report to compare with** (first run after delivery, or expired after 14 days): the change column shows "—" and the header says "no main report to compare with".
- **Fork PR comment**: a fork PR gets no comment, because its token cannot write. The artifact still exists.
- **The Markdown report is longer than a PR comment allows**: the comment keeps the header, the overview and the debt counts, then says "full report in artifact `qa-report`".
- **The report job itself fails**: no gate status changes. The method jobs and the summary keep their results.

## Requirements *(mandatory)*

### Functional Requirements

**Scope**

- **FR-001**: This feature MUST NOT change product code, the existing test pipeline or any gate threshold. Only new QA files, QA workflows and spec documents change (as spec 001, FR-001).
- **FR-002**: The report MUST read only:
  - the result files and plain artifacts that the method jobs of the same run upload;
  - the report data file of earlier successful `main` runs (FR-007, FR-008);
  - the QA fixtures and their git history on the base branch (FR-014).
  It MUST NOT unseal sealed data, call a scanner, or rerun a method.

**Report build**

- **FR-003**: A report job MUST run in `qa` and in `qa-weekly` after every method job, also when method jobs fail. It MUST NOT be a required check, and its outcome MUST NOT change any other job's status.
- **FR-004**: The report MUST be produced in two formats with the same content: one self-contained HTML file and one Markdown file.
  The HTML MUST load no external file, font, script or style, so it opens offline and sends no request.
  The artifact MUST also hold the report's figures as one machine-readable data file, so a later run can compare with it (FR-007), and the PR comment text (FR-006).
- **FR-005**: The report MUST be uploaded as one plain artifact, named `qa-report`, kept 14 days (spec 001, FR-042).
- **FR-006**: On a pull request from a branch of this repository, the report job MUST also post the Markdown report as one PR comment, and update that same comment on each later run.
  Only the report job MAY hold `pull-requests: write`, and only after the leak check (FR-016) passes. It MUST NOT run PR code; it reads only the uploaded results and artifacts.
  Fork PRs, pushes, tags, manual and weekly runs get the artifact only.
- **FR-007**: The overview and each method section MUST show a change column against the report of the latest successful run of the same workflow on `main`, e.g. "foreign writes 189 (+3)" or "survivors 12 (−2)".
  The comparison MUST read only that run's report data file. If none exists or it has expired, the column shows "—" and the report says why.
  A run on `main` compares with the previous successful `main` run.
- **FR-008**: Each `qa` report MUST show a "Latest weekly run" block after the overview: per weekly method, status, headline, run date and a link to that run.
  It MUST read only the data file of the latest successful `qa-weekly` report on `main`. It MUST NOT copy the weekly sections. A block older than 8 days is marked "stale".
- **FR-009**: The run-page summary MUST keep the spec 001 format (one table, at most 15 lines). It MAY add one line that names the `qa-report` artifact.
- **FR-010**: A maintainer MUST be able to build the same report locally from `.qa/`, with one task (`task qa:report`).

**Report content**

- **FR-011**: The report MUST start with a header: workflow, trigger, branch or tag, short commit, run time and an overall status.
- **FR-012**: The overview MUST list one row per method result of the run: plain label, status, headline, change versus the baseline, and a link to its section.
- **FR-013**: Each method that ran MUST have a section with the detail below. Each list MUST be sorted in a fixed order and cut after a fixed number of entries, followed by "and N more".
  - **Coverage (backend, frontend)**: line and branch figures versus the baseline; the 20 files with the largest drop; the 10 least-covered security-relevant modules; the host agent figure, marked "not gated".
  - **Property tests**: per suite, the number of cases and the status; each known finding with property, exception type, deferred target and review date; new findings by suite and property only.
  - **Fuzzing**: suites run, total run time, crash count, open triage issues by opaque number. Never a suite, handler or input name next to a crash (spec 001, FR-045).
  - **Mutation testing**: per module, score, change versus the baseline, killed, survived, not reached; survivors grouped by file, with line and operator; equivalents and deferred survivors as counts.
  - **Formal models (and deep)**: per model, distinct states, depth, run time, whether `MC.cfg` holds and whether `Broken.cfg` is caught, and the invariant names. A failing model shows the invariant that broke and the trace length, not the trace.
  - **DAST**: route and WebSocket coverage; findings counted by severity only, never per rule or route, on every run (rule-level detail stays in the sealed report); API contract errors as counts; the "unknown inventory" count.
  - **SQL placement**: sites per status; per file, the outside-home, formatted and baselined counts; stale baseline entries by file and line.
  - **Table ownership**: per table, owner and foreign-write count by module; unowned tables; unparsed statements by file.
  - **Configuration home**: environment reads by file and line, baselined or new; undocumented variables by name and where they are missing.
  - **Release gate**: each gate condition and whether it held.
  - **Dependency scan (weekly)**: vulnerable package count by severity, and package names with fixed versions.
- **FR-014**: The report MUST end with a debt section:
  - every deferred target from the base branch: method, target, reason, age in days;
  - per baseline, suppression and equivalents file: entry count, stale count in this run, age of the oldest entry;
  - known findings with a review date in the past, marked "review overdue".
  Age is the number of days since the entry first appeared on the base branch.

**Public safety**

- **FR-015**: The report MUST contain only these kinds of values: statuses, counts, figures, file paths, line numbers, module, table, model, property and invariant names, method-defined rule or operator ids, deferred-target text and reasons from reviewed fixtures.
  It MUST NOT contain payloads, fuzz inputs, request or response bodies, URLs with query strings, mutant diffs, stack traces, model traces or tool output.
- **FR-016**: A leak check MUST feed planted secret-like strings and planted forbidden fields into every input of the report builder.
  The check MUST fail if any planted value reaches either output format. It MUST run in CI before the report is uploaded.
- **FR-017**: Job logs of the report job MUST print only progress and counts (spec 001, FR-043).

**Cost**

- **FR-018**: The report job MUST finish within 3 minutes and MUST NOT add to the per-change CI time budget (spec 001, FR-028), because it runs after the slowest method job and is not required.
- **FR-019**: The report builder MUST use only the standard library and the QA tools already pinned by spec 001. A new dependency needs a `# why:` line and a hash pin (constitution IV).

**Dependency scan suppressions**

- **FR-020**: The weekly dependency scan MAY skip an advisory only when `deps-suppressions.json` on the base branch lists it with ecosystem, package, advisory id, a reason of at least 20 characters, a reviewer, the date added and a review date.
  An entry whose review date has passed MUST NOT be applied, so the scan fails again until someone reviews it.
  The report MUST count suppressed advisories, list them in the dependency section, and show entries past their review date as "review overdue" in the debt section (FR-014).

**Plain-language findings**

- **FR-021**: The report and the PR comment MUST open with a summary: one sentence on this run (new failures or none) and the count of known problems by priority.
  A "What needs fixing" table MUST follow, one row per known problem: priority (high, medium, low), kind (product bug, test gap, design debt), problem, fix and the check that found it, most urgent first.
  The text MUST come from `deferred-targets.json` on the base branch (fields `priority`, `kind`, `problem`, `fix`); entries without them are left out of the table, not out of the debt section.
  The report MUST end with a short glossary of the terms it uses.

### Key Entities

- **Method result**: the existing `qa-result-<method>.json` of spec 001: method, status, headline, metrics, baseline, artifact, sealed flag.
- **Method detail**: the plain artifact a method job uploads, e.g. the SQL site list or the mutation survivors. Read only; its format is fixed by spec 001.
- **Report**: one per run. Header, overview, method sections, debt section. Two renderings of the same content, plus one data file with the figures.
- **Comparison**: the change of each figure against the latest successful `main` report of the same workflow.
- **Debt entry**: one deferred target, baseline entry, suppression or equivalent, with its source file, reason and age.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For every `qa` and `qa-weekly` run, a maintainer gets one report that covers 100% of the method results of that run.
- **SC-002**: A maintainer finds the files or items behind any `warn` or `fail` status in under 2 minutes, without opening another artifact.
- **SC-003**: Every number in the report matches the method's own result or artifact. A check compares them on 3 runs with 0 differences.
- **SC-004**: The leak check passes in every run: 0 planted values reach the report.
- **SC-005**: The report is ready within 3 minutes after the last method job ends.
- **SC-006**: The run-page summary stays at most 15 lines plus one link line.
- **SC-007**: The per-change CI time does not grow because of this feature (spec 001, SC-008 method).
- **SC-008**: Every PR from a branch of this repository has exactly one report comment, and it matches the latest run's report.

## Clarifications

### Session 2026-12-15

- Q: May the public report count DAST findings per scanner rule? → A: No. Severity counts only, on every run; rule-level detail stays in the sealed report.
- Q: Where should maintainers read the report, beyond the artifact? → A: Also as one PR comment with the Markdown report, updated on each push; same-repo PRs only.
- Q: Should the report show change since the latest successful `main` run? → A: Yes. A change column against the latest successful `main` report of the same workflow; no stored history.
- Q: Should each `qa` report also show the latest weekly results? → A: Yes. A short "Latest weekly run" block: status, headline, run date and link per weekly method; detail stays in the weekly report.

## Assumptions

- **Readers**: maintainers and contributors. The repository is public, so the report is public-safe by construction. Private detail stays in the sealed artifacts and private advisories of spec 001.
- **Trends**: the report compares with its baseline and with the latest successful `main` report of the same workflow. A trend over many runs is out of scope; it needs stored history.
- **Retention**: 14 days, as other plain artifacts. The PR comment stays with the PR. The report is not published to GitHub Pages or any other host.
- **Age source**: the git history of the base branch. A shallow checkout fetches enough history to date each fixture entry, or ages are shown as "unknown".
- **Method artifacts**: the report reads their current formats. If a method changes its format later, that change updates the report builder in the same PR.
- **Per-list limits**: as in the "Limits and order" table of [data-model.md](data-model.md), e.g. 20 files, 10 modules. Full lists stay in each method's artifact.
- **Language**: English, as the rest of the QA output.
- **Dependencies**: spec 001 is merged on `main` (PRs #9 to #12). Its result schema, artifacts and fixtures are the inputs.
