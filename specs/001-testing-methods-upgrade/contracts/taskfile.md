# Contract: Taskfile tasks and quality scripts

`Taskfile.yml` is a thin local entry point.
Each task calls one script in `scripts/quality/`.
CI calls the scripts directly, so CI does not need go-task.

| Task | Script | Purpose | Needs | Exit codes |
|------|--------|---------|-------|------------|
| `qa` | `qa:cov` → `qa:prop` → `qa:formal` → `qa:sql` → `qa:config` → `qa:sum` | Fast local checks, same as the per-change `qa` jobs except DAST | `.venv`, Node, Java | 0 ok · 1 gate failed · 2 environment missing |
| `qa:cov` | `cov.sh [--with-local]` | Hermetic suite and Vitest under coverage, then gate. `--with-local` also runs the `local` group for the agent figure (not gated). | `.venv`, `frontend/node_modules` | 0 · 1 · 2 |
| `qa:prop` | `prop.sh ci` | Property suites, deterministic | `.venv` | 0 · 1 · 2 |
| `qa:formal` | `formal.sh` | TLC on `MC.cfg` (must hold) and `Broken.cfg` (must fail) | Java 21 | 0 · 1 · 2 |
| `qa:dast` | `dast.sh passive` | Build image, boot, seed, passive ZAP, WebSocket probes | Docker | 0 · 1 · 2 |
| `qa:dast:active` | `dast.sh active` | Full active scan, local disposable instance only | Docker | 0 · 1 · 2 |
| `qa:sql` | `sql.sh` | Semgrep with local rules, offline, then `sqlgate.py` against homes and baseline, then the report-only `sqlowners.py` | `.venv` | 0 · 1 (new violation) · 2 |
| `qa:config` | `config.sh` | ruff TID251 with the QA config, then `confgate.py` (baseline and doc parity) | `.venv` | 0 · 1 (new read or undocumented variable) · 2 |
| `qa:fuzz` | `fuzz.sh [--minutes N]` | Time-boxed fuzzing. Locally, failures go to a local private directory, not an advisory. | `.venv` | 0 · 1 · 2 |
| `qa:mut` | `mut.sh [module]` | Mutation run in a temporary worktree | `.venv`, git | 0 · 1 (below baseline) · 2 |
| `qa:sum` | `sum.py` | Print the summary table from `.qa/` results | Python | 0 |

## Shared rules

- Every script writes `.qa/qa-result-<method>.json` (the directory is gitignored locally through `.git/info/exclude`, not `.gitignore`) and full detail under `.qa/<method>/`.
- Exit code 2 is for a missing environment: no venv, Docker, Java or key. The script prints the fix, as `run-tests.sh` does.
- Environment:
  - `QA_CORPUS_KEY`: optional locally. Without it, nothing is sealed and output stays in `.qa/`.
  - `QA_ADVISORY_TOKEN`: CI only.
- No script writes to tracked files. Mutation works in a temporary worktree.
