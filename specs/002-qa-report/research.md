# Research: QA report

Feature: [spec.md](spec.md). Builds on [spec 001](../001-testing-methods-upgrade/spec.md), merged on `main` (PRs #9 to #12).

## R1 Inputs: one public-safe detail file per method

- **Decision**: the report reads only `qa-result-<method>.json` plus one **detail file** per method. Each detail file holds public-safe fields only. Where a method has no such file today, its job writes one; the report never parses raw tool output.
- **Inventory on 2026-12-15** (artifact uploads in `qa.yml` and `qa-weekly.yml`, files under `.qa/`):

| Method | Detail today | Public-safe? | Action |
|---|---|---|---|
| `cov-py`, `cov-web` | `coverage-backend` (`gateway.json`, `agent.json`, raw coverage.py), `coverage-frontend` (Istanbul) | yes, but raw and large | `covgate.py` also writes `.qa/cov/report-py.json` (backend job) and `.qa/cov/web/report-web.json` (frontend job): top drops versus `coverage-baseline.json` and least-covered security modules, with the functions it already has (`report_files`, `security_modules`). |
| `prop` | `.qa/prop/report.json` (suite, property, baselined), not uploaded | yes; per-suite files hold shrunk inputs and are not public-safe | Upload `report.json` only, as plain artifact `prop-report`. |
| `fuzz` | `fuzz-corpus` (sealed), `crashes.json` (not uploaded) | counts only (spec 001, FR-045) | Report reads the result metrics only. |
| `mut` | `mut` artifact: `report.json` (survivors: file, line, operator, key) and `<module>.jsonl` (with diffs) | `report.json` yes; `.jsonl` no (diffs) | Report reads `report.json` only. |
| `formal`, `formal-deep` | `formal` artifact: `report.json` (protocol, states, depth, invariant, trace length) and TLC logs | `report.json` yes; logs no (traces) | Report reads `report.json` only. |
| `dast` | result metrics (severity counts, coverage); `security-scan` sealed on `main` | metrics yes | Report reads the result metrics only (spec FR-013, clarification on DAST detail). |
| `sql`, `sql-owners`, `config` | `sql` artifact: `sites.json`, `owners.json`, `config.json` | yes | Read as is. |
| `gate` | result metrics | yes | Read as is. |
| deps (weekly) | log lines only; no result | — | The `deps` job writes a result `deps` and `.qa/deps/report.json` (count by severity, package, fixed version). Adds `deps` to the method list. |

- **Rationale**: the method that knows its data decides what is safe. The report builder stays a renderer with an allowlist, not a parser of 8 tool formats.
- **Alternatives considered**: parse raw artifacts in the report (coverage.py JSON, mutation JSONL, TLC logs): more code, and diffs and traces would pass through the builder; one wrong field leaks.

## R2 Report builder

- **Decision**: one standard-library script, `scripts/quality/report.py`, that loads the inputs into one **report data** object, validates it against an allowlist schema, then renders Markdown and HTML from that object.
  - HTML: one file, inline CSS, no script, no external link except links to GitHub run and issue pages. Semantic tables (`<th scope>`), headings per section, status as text plus icon (never colour only), so it reads with a screen reader and in print (constitution VII applies by analogy).
  - Markdown: GitHub-flavoured, same sections, `<details>` blocks for long lists.
  - Data file: `report.json`, the validated report data, used by later runs (spec FR-007, FR-008).
- **Rationale**: standard library only (constitution IV); `sum.py` and `result.py` already follow this pattern. One data object for three outputs means the outputs cannot drift.
- **Alternatives considered**: Jinja2 templates (a new dependency for a few tables); a static site generator (heavy, external assets).

## R3 Public safety by construction

- **Decision**: every string in the report data passes one check before rendering:
  - field allowlist per section (data-model.md);
  - value rules per field type: path (`^[A-Za-z0-9_./-]+$`, repo-relative), identifier (`^[A-Za-z0-9_.:/-]{1,120}$`), number, status enum, reviewed text (reasons and targets, read from fixtures on the base branch only);
  - the secret-pattern check of `result.py` (`sum_check.py` patterns) on every string;
  - a rejected value is replaced by `[withheld]` and counted; any `[withheld]` fails the report job (spec FR-016 edge case).
- **Leak check** (`report_check.py`, spec FR-016): plants secret-like strings, a URL with a query string, a diff hunk, a stack trace and a TLC trace into every input file, builds the report, and fails if any planted value appears in `report.md`, `report.html` or `report.json`. Runs before upload in every report job.
- **Rationale**: mirrors `sum_check.py` (spec 001, FR-043), extended to the larger input set.

## R4 Where it runs and permissions

- **Decision**: two new jobs per workflow.
  - `report` (`needs:` every method job, `if: always()`): `contents: read`, `actions: read`, `issues: read` (open `qa:fuzz-triage` issue numbers for the fuzz section; a job-level `permissions` block sets every other scope to none). Skipped jobs (e.g. `gate` on PRs) are expected. Downloads this run's results and detail artifacts, plus the comparison data (R5), builds, runs the leak check, uploads `qa-report` (14 days). Not a required check (spec FR-003).
  - `report-comment` (`qa` only; `needs: report`; `if:` pull request and `github.event.pull_request.head.repo.full_name == github.repository`): `pull-requests: write` only. **No checkout**: it downloads `qa-report` and posts `report.md` with `gh api` from an inline step. It runs no PR code, so spec 001 FR-035 holds for it.
- **Sticky comment**: the first line of the comment is the marker `<!-- qa-report -->`. The step lists the PR's comments, edits the one that starts with the marker and is authored by `github-actions[bot]`, else creates one. Body limit 65 536 characters: `report.py` writes `comment.md`, cut per spec edge case (header, overview, weekly block, debt counts, then "full report in artifact `qa-report`").
- **Trust note**: on `pull_request`, the workflow file comes from the PR. A same-repo PR author already has write access, so the comment permission grants nothing new; fork PRs get a read-only token and no comment job (spec FR-006).
- **Alternatives considered**: `pull_request_target` or `workflow_run` to comment from a privileged context: forbidden by spec 001 FR-035. A third-party sticky-comment action: a new pinned dependency for 15 lines of `gh api`.

## R5 Comparison with `main` and the latest weekly run

- **Decision**: the `report` job finds the latest **successful** run of the same workflow on `main` (`gh run list --workflow <file> --branch main --status success --limit 1`), excluding the current run, and downloads only its `qa-report` artifact (`gh run download <id> -n qa-report`), with `actions: read`. It reads `report.json` from it.
  - The `qa` report does the same for `qa-weekly` to fill the "Latest weekly run" block (spec FR-008).
  - Missing, expired (14 days) or malformed data: the column shows "—" and the header says why.
- **Change values**: numbers only, signed; lists compare by key (file, table, module) and show added and removed counts, e.g. "foreign writes 189 (+3)".
- **Rationale**: no stored history (clarification on the `main` comparison), no new secret, the existing token suffices.
- **Alternatives considered**: `actions/cache` keyed on `main` (evicted unpredictably); a data branch (a write token on `main` runs, and a growing branch).

## R6 Debt section and ages

- **Decision**: entries come from the base branch through `basefile.py` (spec 001, FR-034): `deferred-targets.json`, every baseline, suppression and equivalents file under `tests/fixtures/quality/`.
  - Age: days since the entry first appeared on the base branch. `report.py` runs one `git log --reverse --format='%H %cs' <base> -- <file>` per fixture file, parses each version as JSON, and records the first commit date where each entry key appears (entries span several lines, so diff lines alone would miss keys); a shallow clone gives "unknown"; this needs history, so the `report` job checks out with `fetch-depth: 0`, `persist-credentials: false`.
  - Entry key: `target` (deferred), `(file, rule, line_sha, occurrence)` (SQL), `(file, line_sha, occurrence)` (config), `key` (mutation equivalents), `(suite, property)` (prop findings), the rule id (DAST suppressions), the API operation (contract baseline).
  - `review_by` in the past → "review overdue".
- **Cost**: the repository history is small (< 1 000 commits); a full fetch takes seconds.
- **Alternatives considered**: an `added` date field in each fixture: changes 7 fixture formats and their gates.

## R7 Time budget

- **Decision**: the report job has `timeout-minutes: 5`; target under 3 minutes (spec FR-018, SC-005). Measured parts: download artifacts (~10 s), full fetch (~5 s), build (< 5 s), leak check (< 10 s). It ends after the slowest method job (`cov-py`, ~25–34 min), so the PR wall time grows by its own run time only for the summary, which already waits for all jobs. Not required, so merge is not held by it.

## R8 Summary link

- **Decision**: `sum.py` adds one line under the table: "Full report: artifact `qa-report` (and the PR comment)". The `sum` job does not wait for `report`; the line names the artifact, not a URL. Contract change to spec 001 `contracts/summary.md`: at most 15 lines plus this line (spec FR-009, SC-006).

## Open items

- **O1**: `docs/QUALITY.md` (spec 001, T079) is on branch `001-testing-methods-polish`, not yet on `main`. This feature's docs task adds a "Reading the report" section to it after that branch merges.
