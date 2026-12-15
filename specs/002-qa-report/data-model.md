# Data model: QA report

All files are JSON, UTF-8. Paths are repo-relative. "Public-safe" means the value types of [contracts/report-data.schema.json](contracts/report-data.schema.json) only.

## Method result (existing, spec 001)

`.qa/qa-result-<method>.json`, schema [qa-result.schema.json](../001-testing-methods-upgrade/contracts/qa-result.schema.json).
Change: the `method` enum gains `deps` (weekly dependency scan).

## Detail files (inputs, one per method)

| Method | File (artifact) | Fields read by the report |
|---|---|---|
| `cov-py` | `.qa/cov/report-py.json` (`coverage-backend`) **new** | `areas[]: {area, line, branch, base_line, base_branch, gated}`, `drops[]: {file, line, base_line, delta, in_ci}`, `least_covered_security[]: {file, line, in_ci}` (per-file line % only) |
| `cov-web` | `.qa/cov/web/report-web.json` (`coverage-frontend`) **new** | `areas[]`, `drops[]` as `cov-py` |
| `prop` | `.qa/prop/report.json` (`prop-report`) **new upload** | `findings[]: {suite, property, baselined}`, `stale_baseline[]: {suite, property}`; `deferred` and `review_by` from `prop-findings.json` on the base branch |
| `fuzz` | `.qa/fuzz/triage.json` (written by the `report` job) | open `qa:fuzz-triage` issue numbers only; otherwise result metrics |
| `mut` | `.qa/mut/report.json` (`mut`) | per module: `killed, survived, equivalent, timeout, not_run, score, baseline, status`, `survivors[]: {file, line, operator, deferred}` |
| `formal`, `formal-deep` | `.qa/formal/report.json` (`formal`, `formal-deep`) | per model: `protocol, distinct, depth, seconds, mc, mc_violated, broken, broken_invariant, broken_trace_steps` |
| `dast` | none | result metrics only |
| `sql` | `.qa/sql/sites.json` (`sql`) | `file, line, rule, status, home` |
| `sql-owners` | `.qa/sql/owners.json` (`sql`) | `table, module, op, file, line, kind` |
| `config` | `.qa/sql/config.json` (`sql`) | `new_reads[], stale[], undocumented[], unused_exempt[]` |
| `gate` | none | result metrics only |
| `deps` | `.qa/deps/report.json` (`deps`) **new** | `findings[]: {ecosystem, package, version, severity, fixed_in}`, `suppressed[]: {ecosystem, package, id, review_by}` (entries of `deps-suppressions.json` applied in this run, FR-020) |

**Never read**: per-suite prop files (shrunk inputs), `crashes.json`, `*.jsonl` mutation files (diffs), TLC logs (traces), `semgrep.json` (source lines), anything sealed.

## Report data (`report.json`, output)

One object per run. Validated against the schema before rendering.

| Field | Type | Rule |
|---|---|---|
| `v` | `1` | Required. |
| `workflow` | `qa` \| `qa-weekly` | Required. |
| `run` | `{id, url, trigger, ref, commit, started}` | `url` is a `https://github.com/<repo>/actions/runs/<id>` link only. |
| `status` | `pass` \| `warn` \| `fail` | Worst method status; `skip` does not count. |
| `overview[]` | `{method, label, status, headline, value, delta_baseline, delta_main}` | One per result file, in `result.METHODS` order. `value` is the method's primary figure (`report.PRIMARY`), the base of `delta_main`. |
| `weekly` | `{run, date, stale, rows[]}` \| `null` | `qa` only (spec FR-008), from `.qa/report-weekly/report.json`. `rows[]`: `{method, label, status, headline}` of the weekly overview; sections are never copied. `stale` when older than 8 days. |
| `sections[]` | `{method, available, reason, tables[]}` | One per method that ran. `available: false` + `reason` when the detail file is missing or invalid. |
| `tables[]` | `{title, columns[], rows[][], total, shown, artifact, vs_main}` | Cells are public-safe values. `total > shown` renders "and N more (full list in artifact `artifact`)". `vs_main` is `{added, removed}` by first-column key, or `null`. |
| `debt` | `{targets[], files[], overdue[]}` | See Debt entry. |
| `compare` | `{main_run, main_date, reason}` | `reason` when no `main` report was found. |
| `withheld` | int | Count of values replaced by `[withheld]`. Must be 0, or the job fails. |

### Limits and order

| List | Order | Shown |
|---|---|---|
| Coverage drops | largest drop first, then path | 20 |
| Least-covered security modules | lowest line % first | 10 |
| Mutation survivors | by file, then line | 20 files; per file all lines, max 30 |
| SQL sites per file | most outside-home + formatted first | 20 |
| Foreign writes | per table, most writes first | 20 tables |
| Config reads | by file, then line | all (≤ 50) |
| Debt targets | oldest first | all |

## Debt entry

`{source, key, method, reason, age_days, review_by, overdue}`

- `source`: fixture file name, e.g. `sql-baseline.json`.
- `key`: the entry key per fixture (research R6), rendered as text.
- `reason`: reviewed text from the fixture on the base branch.
- `age_days`: days since the entry first appeared on the base branch, or `null` ("unknown") when history is missing.
- `overdue`: `review_by` earlier than the run date.

Per file: `{source, entries, stale, oldest_days}`. `stale` comes from this run's method result or detail file.

## Comparison

- `delta_main` for a number: this run minus the `main` report value, signed. `null` → "—".
- For keyed lists (files, tables, modules, survivors): `{added, removed}` counts against the same list in the `main` report. Computed only when neither list was cut (`total == shown`); else `null`. Key: the first column, or suite and property for property findings (`report.KEY_COLUMNS`).
- The `main` report is the latest successful run of the same workflow on `main`, excluding the current run. On `main` itself it is the previous one.

## State: report job

```text
fetch inputs ──► validate ──► build data ──► leak check ──► upload qa-report ──► (PR, same repo) post comment
       │              │                           │
       └─ missing ────┴─ section "not available"   └─ any [withheld] or planted value ► job fails, nothing uploaded
```
