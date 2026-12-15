# Implementation Plan: QA report

**Branch**: `002-qa-report` | **Date**: 2026-12-15 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/002-qa-report/spec.md`

## Summary

Each `qa` and `qa-weekly` run gets one public-safe report: HTML, Markdown and a data file, in the artifact `qa-report`.
Same-repo PRs also get the Markdown report as one sticky comment.
The report has an overview, one section per method, a change column against the latest successful `main` report, a "Latest weekly run" block (in `qa`) and a debt section with ages.
A standard-library builder (`scripts/quality/report.py`) renders all three outputs from one validated data object. A leak check runs before every upload.
Method jobs that lack a public-safe detail file get one (coverage, property tests, dependency scan). Product code does not change.

## Technical Context

**Language/Version**: Python 3.12 (runner, as the other QA jobs); POSIX `sh` for workflow steps.

**Primary Dependencies**: standard library only. `gh` CLI (preinstalled on GitHub runners) for run lookup, artifact download and the PR comment. Reuses `result.py`, `sum.py`, `basefile.py`, `covgate.py`.

**Storage**: none. Inputs are this run's artifacts; comparison data is the latest `main` run's `qa-report` artifact (14-day retention).

**Testing**: `report.py --self-test` (fixture inputs → expected sections), `report_check.py` (leak check, spec FR-016), a cross-check of report figures against each method result (spec SC-003). Fixtures in `tests/fixtures/quality/report-selftest/`, synthetic only.

**Target Platform**: GitHub-hosted `ubuntu-latest`; local Linux and macOS through `task qa:report`.

**Project Type**: CI tooling (QA scripts and workflows).

**Performance Goals**: report job ≤ 3 min (spec FR-018); `timeout-minutes: 5`.

**Constraints**: public-safe allowlist output (spec FR-015, FR-016); no network except GitHub; no new dependency; HTML self-contained; PR comment ≤ 65 536 characters.

**Scale/Scope**: 13 methods (12 of spec 001 plus `deps`), ~2 500 SQL sites, ~1 100 mutants per module slice, ~60 debt entries; report HTML ≤ 1 MB.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|---|---|---|
| I. Security First | ✅ Pass | Public-safe by construction: allowlist schema, value rules, secret patterns, `[withheld]` fails the job, leak check before upload (research R3). Sealed data stays sealed. The comment job holds `pull-requests: write` only, runs no PR code, and does not run on forks (R4). |
| II. Invariants | ✅ Pass | No enforcing code changes. Formal sections show invariant names only. |
| III. Every change tested; releases gated | ✅ Pass | Self-test, leak check and figure cross-check run in CI. No gate threshold changes (spec FR-001); the report is never a required check. |
| IV. Few, pinned, verified dependencies | ✅ Pass | Standard library and the runner's `gh`. No new pin. |
| V. Agent separate and signed | ✅ N/A | Agent untouched. |
| VI. Compatibility | ✅ Pass | Result schema gains one method (`deps`) and the summary gains one line: additive. Spec 001 contracts are updated in this feature (Complexity Tracking #1). |
| VII. Design system, accessible | ✅ Pass | The HTML is not product UI, so it does not use the design system. It is still accessible: semantic tables, headings, text status labels, contrast ≥ 4.5:1, no colour-only meaning. |
| VIII. Explain the why | ✅ Pass | `docs/QUALITY.md` gains "Reading the report" (open item O1). Comments in English. |
| Home for everything | ✅ Pass | All files in `scripts/quality/`, `tests/fixtures/quality/`, `.github/workflows/qa*.yml`, `Taskfile.yml`: homes set by amendment v1.1.0. |

**Post-design re-check (after Phase 1)**: unchanged, all pass. The design adds no secret, no external host and no product path.

## Project Structure

### Documentation (this feature)

```text
specs/002-qa-report/
├── plan.md              # this file
├── research.md          # R1–R8, open item O1
├── data-model.md        # report data, detail files, debt entry, comparison
├── quickstart.md        # local and CI validation
├── contracts/
│   ├── report-data.schema.json   # report.json allowlist schema
│   ├── report-layout.md          # sections, order, limits, both renderings
│   └── pr-comment.md             # sticky comment rules and cut
└── checklists/requirements.md
```

### Source Code (repository root)

```text
scripts/quality/
├── report.py            # NEW: build report.json, report.md, report.html, comment.md; --self-test
├── report_check.py      # NEW: leak check (planted values never reach any output)
├── report_fetch.sh      # NEW: download the latest main / weekly report data for the comparison
├── report.sh            # NEW: qa:report entry point: build, then leak check
├── deps_report.py       # NEW: weekly dependency scan → result `deps` and .qa/deps/report.json
├── covgate.py           # CHANGED: also writes .qa/cov/report-py.json and .qa/cov/web/report-web.json (top drops, least-covered security modules)
├── result.py            # CHANGED: METHODS gains "deps"
├── sum.py               # CHANGED: one "Full report" line under the table; label for "deps"
└── README.md            # CHANGED: report section
tests/fixtures/quality/report-selftest/   # NEW: synthetic inputs for --self-test and the leak check
.github/workflows/
├── qa.yml               # CHANGED: prop uploads prop-report; jobs report and report-comment
└── qa-weekly.yml        # CHANGED: deps writes result + detail; job report
Taskfile.yml             # CHANGED: qa:report
docs/QUALITY.md          # CHANGED after O1: "Reading the report"
specs/001-testing-methods-upgrade/contracts/
├── summary.md           # CHANGED: + one link line
└── qa-result.schema.json # CHANGED: method enum + "deps"
```

**Structure Decision**: QA tooling only, in the homes spec 001 set up. One builder script with a self-test, as the other `scripts/quality/` gates. No product path appears in the change (spec FR-001); the spec 001 scope guard (quickstart §0) must stay empty.

## Delivery order

1. **Detail files** (R1): `covgate.py` report, `prop-report` upload, `deps` result and detail. Each is useful on its own and testable before the report exists.
2. **Builder** (R2, R3): `report.py` with report data, Markdown and HTML, self-test fixtures, `report_check.py`.
3. **CI** (R4, R7): `report` job in both workflows, artifact `qa-report`; then `report-comment` in `qa`.
4. **Comparison** (R5): `report_fetch.sh`, change columns, "Latest weekly run" block.
5. **Debt** (R6): ages from base-branch history.
6. **Summary line and docs** (R8, O1).

US1 is steps 1–3 for `qa` (MVP). US2 is step 3 for `qa-weekly` plus the `deps` detail. US3 is step 5.

## Complexity Tracking

| Deviation | Why needed | Simpler alternative rejected because |
|---|---|---|
| 1. Changes two spec 001 contracts (`summary.md` + one line; result schema + `deps`) | Spec FR-009 adds the link line; the weekly dependency scan needs a result to appear in the report. | Keeping the contracts frozen would leave the dependency scan out of the report and the report unlinked from the run page. Both changes are additive. |
| 2. A job with `pull-requests: write` in a `pull_request` workflow | Spec FR-006 (clarification on the PR comment). | `pull_request_target`/`workflow_run` are banned by spec 001 FR-035. The job checks out nothing and runs only an inline `gh api` step, so it runs no PR code. |
