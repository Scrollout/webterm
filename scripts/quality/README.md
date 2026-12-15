# scripts/quality

QA tooling for spec 001 (testing methods upgrade).
These scripts measure the product. They never change it.
Task names, inputs and exit codes are in [contracts/taskfile.md](../../specs/001-testing-methods-upgrade/contracts/taskfile.md).

## Shared rules

- Exit codes: `0` ok, `1` gate failed, `2` environment missing (the script prints the fix).
- Output goes to `.qa/` at the repository root:
  - `.qa/qa-result-<method>.json`: one public-safe result per method ([qa-result.schema.json](../../specs/001-testing-methods-upgrade/contracts/qa-result.schema.json));
  - `.qa/<method>/`: full detail.
- `.gitignore` is frozen by the spec. Exclude `.qa/` once per clone:

  ```bash
  echo .qa/ >> .git/info/exclude
  ```

- Install the Python tools with hashes only:

  ```bash
  ./.venv/bin/pip install --require-hashes -r scripts/quality/requirements.txt
  ```

## Install go-task (optional)

`Taskfile.yml` is the local entry point.
Every task is one script call, so the scripts also work without go-task.

`# why:` go-task: declarative task runner with dependencies; make stays operator-only (Factor 12).

Pinned release: **v3.55.0**.

| Platform | Archive | SHA-256 |
|----------|---------|---------|
| `linux_amd64` | `task_linux_amd64.tar.gz` | `82ed42072d958476ee5da1619366bcc6bff06cc567eb1403e83be3b03a21dd03` |
| `linux_arm64` | `task_linux_arm64.tar.gz` | `6dadcfe592c04b1ac4cbb3175cf4388a61e01359ce699164a2ddf441a50d36db` |
| `darwin_arm64` | `task_darwin_arm64.tar.gz` | `d6629cdfda5a490e4290e8cba9641c12fe50c7a821689462fc76a1b83ade4c82` |

e.g. on `linux_amd64`:

```bash
curl -fsSLO https://github.com/go-task/task/releases/download/v3.55.0/task_linux_amd64.tar.gz
echo "82ed42072d958476ee5da1619366bcc6bff06cc567eb1403e83be3b03a21dd03  task_linux_amd64.tar.gz" | sha256sum -c
tar -xzf task_linux_amd64.tar.gz task && install -m 0755 task ~/.local/bin/task
```

If `sha256sum -c` fails: stop. Do not install the binary.

## Files

**`requirements.txt`**: exact pins with hashes for coverage, Hypothesis, Cosmic Ray, Semgrep, sqlglot, Schemathesis and ruff, plus their dependencies.
A `# why:` line sits above each top-level pin.
It never enters the image.

**`npm-pins.json`**: version, `sha512` integrity and `reason` for `@vitest/coverage-v8`.
The version must equal `vitest` in `frontend/package-lock.json`.
`cov.sh` refuses an entry with an empty `reason`.

**`result.py`**: library and CLI.
`write_result(...)` validates one result against the schema and writes `.qa/qa-result-<method>.json`.
Non-number metrics, unknown fields and long headlines are refused.
Inputs: method, status, headline, metrics. Output: the JSON file. Raises `ValueError` on a bad result.

**`sum.py`**: reads `.qa/qa-result-*.json` and prints the summary table (at most 15 lines) per [summary.md](../../specs/001-testing-methods-upgrade/contracts/summary.md).
Writes to `$GITHUB_STEP_SUMMARY` when set, else to stdout. Options: `--dir`, `--title`. Always exits 0.

**`sum_check.py`**: the summary leak check.
Plants secret-like strings in results, then checks that `result.py` refuses them and `sum.py` never prints them.
Exit 1 on any leak.

**`seal.py`**: `seal` and `unseal` for private detail (DAST reports, fuzz corpus).
HKDF-SHA256 from `QA_CORPUS_KEY` (base64, 32 bytes) with label `qa-corpus` or `qa-dast`, then AES-GCM.
Header: `QASEAL1`, key id, nonce. Exit 2 without a key: no plaintext fallback. `--self-test` checks round trip and tamper detection.

**`basefile.py <path>`**: prints a baseline file from the base branch on pull requests (`origin/$GITHUB_BASE_REF`), else from the working tree.
A PR can't loosen its own gate. `--allow-missing` accepts a file that the base branch does not have yet.
Exit 1 if missing, 2 if the base ref can't be read.

**`coveragerc`**: coverage.py configuration. Branch coverage, parallel data files, `patch = subprocess`, sources `gateway/app` and `agent`.

**`pycov`**: the `PY` wrapper for `scripts/run-tests.sh`.
Runs a test file under `coverage run`. Passes stdin (`-`) and non-file arguments to plain Python.
The interpreter comes from `QA_PY`, else `./.venv/bin/python`, else `python3`.

**`cov.sh [--part py|web|all] [--with-local]`**: `qa:cov`. CI runs `--part py` (job `cov-py`) and `--part web` (job `cov-web`). Runs `run-tests.sh ci` under `pycov`, combines the data, writes the gateway and agent reports, then runs Vitest with v8 coverage, then `covgate.py`.
`--with-local` also runs the `local` group (needs tmux and the real agent). It adds to the agent figure only and never gates.
Exit 0, 1 (tests or gate failed) or 2 (no venv, no `node_modules`, integrity mismatch).

**`covgate.py`**: compares the gateway and frontend figures with `tests/fixtures/quality/coverage-baseline.json` (read through `basefile.py`).
Fails if a figure drops more than the tolerance (0.5 points).
Prints the top 10 files by drop and the 10 least-covered security-relevant modules. Reports the agent figure, never gated.
Writes the results `cov-py` and `cov-web`.
A missing baseline fails, except on the pull request that adds the QA tooling itself (the base branch has no `covgate.py` yet). Locally, `QA_ALLOW_MISSING_BASELINE=1` reports without a baseline.

**`tests/fixtures/quality/coverage-incompatible.json`**: suites that fail only under coverage, each with a reason (20+ characters) and a reviewer.
If every failed suite is on this list, `cov-py` is `warn`, not `fail`. Any other failure still fails.
The gate reads the list from the base branch, so a PR cannot add to it for its own run. The existing test pipeline still runs these suites without coverage.
`--write-baseline FILE` writes a new baseline from a green run (maintainers only, T018).

The scripts for the later stories (`prop.sh`, `formal.sh`, `dast.sh`, `sql.sh`, `config.sh`, `fuzz.sh`, `mut.sh` and their helpers) are added by those stories. Their tasks exist in `Taskfile.yml` already.
