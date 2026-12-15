# Quickstart: validate the QA report

Contracts: [report-data.schema.json](contracts/report-data.schema.json), [report-layout.md](contracts/report-layout.md), [pr-comment.md](contracts/pr-comment.md). Data: [data-model.md](data-model.md).

## Prerequisites

- Spec 001 tooling on `main`, `.venv` with `scripts/quality/requirements.txt`.
- `gh` logged in, for the comparison and CI steps.

## 0. Scope guard

Run the spec 001 quickstart §0 command against `main...HEAD`. **Expected**: empty output (spec FR-001).

## 1. Local report from existing results

```bash
task qa:sql && task qa:config && task qa:formal
task qa:report
```

**Expected**:
- `.qa/report/report.json`, `report.md`, `report.html`, `comment.md` exist.
- The overview lists the 4 results found; the other methods do not appear.
- `report.html` opens offline with no network request (browser dev tools: 0 requests).
- The log prints counts only.

## 2. Self-test and leak check

```bash
python3 scripts/quality/report.py --self-test
python3 scripts/quality/report_check.py
```

**Expected**:
- The self-test builds the synthetic inputs in `tests/fixtures/quality/report-selftest/` and matches every section against expectations: exit 0.
- The leak check plants secret-like strings, a query-string URL, a diff hunk, a stack trace and a TLC trace in every input. Exit 0, and "0 planted values in output".
- **Negative check**: disable one allowlist rule in a scratch copy; the leak check must exit 1.

## 3. Missing and broken inputs

- Delete `.qa/sql/owners.json`, run `task qa:report`: the ownership section says "Detail not available: artifact `sql` missing owners.json"; exit 0.
- Put a non-number in a result metric: `result.py` refuses it; the report shows the method as "invalid result"; exit 0.

## 4. Comparison with `main`

```bash
sh scripts/quality/report_fetch.sh --main-only && task qa:report
```

**Expected**: the header names the `main` run; the change column shows signed numbers. With no `main` report: "—" and the reason.

## 5. CI on a PR

Open a PR from a branch of this repository.

**Expected**:
- Job "Quality report" ends within 3 min after the last method job (SC-005); not required.
- Artifact `qa-report` (14 days) holds the four files.
- The PR has one comment starting with `<!-- qa-report -->`. A second push updates it; the PR still has one (SC-008).
- The run-page summary has the table (≤ 15 lines) plus one "Full report" line (SC-006).
- Every overview figure equals its `qa-result-*.json` (SC-003): `report.py --cross-check .qa`.

## 6. Fork PR and weekly run

- Fork PR: no comment job; artifact present.
- Manual `qa-weekly` on `main`: the report has mutation, fuzz (counts only), deep formal and dependency sections. The next `qa` report shows its "Latest weekly run" block.

## 7. Record

Record times, sizes and checks in `checklists/run-log.md`.
