# Quickstart: Validate the Testing Methods Upgrade

This guide proves each method end to end, locally and in CI.
Task and script contracts: [contracts/taskfile.md](contracts/taskfile.md).
Data files: [data-model.md](data-model.md).

## Prerequisites

- The repository checkout on `001-testing-methods-upgrade`, after amendment v1.1.0 has landed.
- `.venv` with the gateway and test dependencies, as in `CONTRIBUTING.md`, plus the QA pins:

```bash
./.venv/bin/pip install --require-hashes -r scripts/quality/requirements.txt
```

- Node 24 with `frontend/node_modules`.
- Java 21.
- Docker.
- go-task (optional; each task names its script).
- `.git/info/exclude` contains `.qa/`.

## 0. Scope guard (SC-009)

```bash
git diff --stat main...HEAD -- gateway/app frontend/src agent site deploy Dockerfile 'docker-compose*.yml' install.sh upgrade.sh rollback.sh remove.sh deploy.sh setup.sh Makefile scripts/run-tests.sh .github/workflows/docker-publish.yml .github/workflows/security-scan.yml .github/workflows/codeql.yml .github/workflows/release-notes.yml frontend/package.json gateway/requirements.txt gateway/requirements-dev.txt
```

**Expected**: empty output.

## 1. Coverage (US1)

```bash
task qa:cov
```

**Expected**:
- Gateway and frontend reports show line and branch figures per file.
- An agent figure shows the label "not gated".
- The gate passes against `coverage-baseline.json`.
- `run-tests.sh` reports the same pass count as `make test`.

**Negative check**:
1. In a scratch copy, delete one hermetic suite's call to a covered function.
2. Run `task qa:cov` again.

**Expected**: exit 1, and the files that lost coverage are listed.

## 2. DAST (US2)

```bash
task qa:dast          # passive, ≤ 5 min
task qa:dast:active   # active, Owner + Viewer passes with step-up
```

**Expected**:
- Findings are counted by severity.
- Route coverage is ≥ 90% of the `scripts/route-matrix.py` routes.
- `dast_ws.py` reports every probe.
- The Viewer pass gets 0 2xx responses from routes its role does not permit.
- `dast_authz.py` reports 0 BOLA, BFLA or BOPLA hits.
- The ZAP container has no route out (`--internal` network).
- The job log shows counts only.

**Negative checks**:
- Point `dast.sh` at any host other than `127.0.0.1`. **Expected**: refusal, exit 2.
- Add a suppression with an empty `reason`. **Expected**: the gate rejects the file.

**Contract test** (part of `task qa:dast`):
- Passive: `GET`/`HEAD` only, ≤ 3 min, counts in the log (operations, failures, baselined, empty response schemas).
- Active: every method; exit 1 on a server error not in `api-contract-baseline.json`.
- Negative check: in a scratch build, make one handler raise; the active contract test must fail on it.

## 3. Property tests and fuzzing (US3)

```bash
task qa:prop                 # deterministic: run twice, same result
task qa:fuzz -- --minutes 2  # short local campaign
```

**Expected**:
- 7 targets, ≥ 500 cases each, every suite under 420 s.
- Two runs on the same commit give identical results.
- The fuzz output appears in `.qa/fuzz/` only.

**Negative check**: in a scratch branch, add a property that is false.
**Expected**:
- a shrunk, minimal input is printed locally;
- in CI, the log shows only `crash found, triage pending`.

## 4. Mutation (US4)

```bash
task qa:mut -- gateway/app/authz.py
```

**Expected**:
- A per-module score and a survivor list with file and line.
- `git status` is clean afterwards, because the work happened in a worktree under the temp directory.

## 5. Formal models (US5)

```bash
task qa:formal
```

**Expected**:
- For each of the 5 models, `MC.cfg` holds and `Broken.cfg` is caught, with a counterexample trace.
- Each model runs in ≤ 2 min.

## 5a. SQL placement (US6)

```bash
task qa:sql
```

**Expected**:
- One line per status count: in home, outside home, formatted, baselined, stale.
- Exit 0 on the current code: every existing violation is in `sql-baseline.json`.
- Runs in ≤ 2 min (SC-011).

**Negative check**: run `scripts/quality/sqlgate.py --self-test`.
It feeds `tests/fixtures/quality/sql-selftest/` (one query outside every home, one f-string SQL) and must exit 1 for both.

**Configuration home**:

```bash
task qa:config
```

- Counts: environment reads (in baseline, new), variables, undocumented.
- Exit 0 on the current code: the 13 existing reads are baselined, and existing undocumented variables are exempt with reasons.
- Negative check: `scripts/quality/confgate.py --self-test` uses `tests/fixtures/quality/config-selftest/` (one `os.getenv` outside `config.py`, one `from os import environ` alias, one undocumented `_str("WEBTERM_X_TEST", "")`) and must exit 1 for each.

**Ownership report** (same task, report only):
- One line with counts: tables, owned, unowned, foreign writes, unparsed.
- Exit 0 even with foreign writes; the result status is `warn` (FR-056).
- Unparsed SQL texts are ≤ 5% (SC-012).

## 6. Summary report

```bash
task qa:sum
```

**Expected**: one table of ≤ 15 lines in the [summary contract](contracts/summary.md) format, with no finding detail.

## 7. CI

1. Open a PR from this branch to `main` on `Scrollout/webterm`.

   **Expected**:
   - The `qa` workflow runs `cov-py`, `cov-web`, `prop`, `formal`, `dast` (passive), `sql` and `sum`.
   - Each job ends within its budget (plan Performance Goals), and `qa` ends before the existing pipeline, or within the fixed 32-min reference while it is disabled (FR-028).
   - The run page shows one summary table.

2. Run `qa-weekly` manually from the Actions tab.

   **Expected**:
   - `fuzz`, `mut`, `formal-deep` and `sum` run.
   - A planted failure creates a private advisory draft and a generic `qa:fuzz-triage` issue.

3. Run `qa` manually with the inputs `depth=active` and `gate=true`. Do not push a tag.

   **Expected**:
   - `qa / dast` runs at active depth.
   - `qa / gate` reports the release state.
   - Why not push a test tag: any `v*` tag also triggers `docker-publish`, which publishes an image until D1 is done.
