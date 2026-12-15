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

**`requirements.txt`**: exact pins with hashes for coverage, Hypothesis, Cosmic Ray, Semgrep, sqlglot, Schemathesis, ruff, Bandit and pip-audit, plus their dependencies.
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
The last line points to the full report (`qa-report`). It is not counted in the 15 lines.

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

**`cov.sh [--part py|web|all] [--with-local]`**: `qa:cov`. CI runs `--part py` (job "Backend test coverage", id `cov-py`) and `--part web` (job "Frontend test coverage", id `cov-web`). Runs `run-tests.sh ci` under `pycov`, combines the data, writes the gateway and agent reports, then runs Vitest with v8 coverage, then `covgate.py`.
`--with-local` also runs the `local` group (needs tmux and the real agent). It adds to the agent figure only and never gates.
Exit 0, 1 (tests or gate failed) or 2 (no venv, no `node_modules`, integrity mismatch).

**`covgate.py`**: compares the gateway and frontend figures with `tests/fixtures/quality/coverage-baseline.json` (read through `basefile.py`).
Fails if a figure drops more than the tolerance (0.5 points).
Prints the top 10 files by drop and the 10 least-covered security-relevant modules. Reports the agent figure, never gated.
Writes the results `cov-py` and `cov-web`, and the detail files `.qa/cov/report-py.json` and `.qa/cov/web/report-web.json` for the QA report.
A missing baseline fails, except on the pull request that adds the QA tooling itself (the base branch has no `covgate.py` yet). Locally, `QA_ALLOW_MISSING_BASELINE=1` reports without a baseline.

**`tests/fixtures/quality/coverage-incompatible.json`**: suites that fail only under coverage, each with a reason (20+ characters) and a reviewer.
If every failed suite is on this list, `cov-py` is `warn`, not `fail`. Any other failure still fails.
The gate reads the list from the base branch, so a PR cannot add to it for its own run. The existing test pipeline still runs these suites without coverage.
`--write-baseline FILE` writes a new baseline from a green run (maintainers only, T018).

### Property tests and fuzzing (User Story 3)

These suites test the product; they never change it. A failing property is a **finding**, recorded in a structured report.

**`tests/prop/*_prop.py`**: 7 suites (paths, network names, agent frames, MQTT, CSV hosts, command guard, OSC 133). Plain scripts on Hypothesis; `_profiles.py` is the shared harness.
Each finding goes to `.qa/prop/<suite>.json` with the property, the exception type and the shrunk input. The console shows the input only locally (`QA_SHOW_INPUT=1`), never in CI.
A known finding gets its own `prop_known_*` regression property with the failing input as `@example`. The generated property then skips only that input class, so it can still find other defects.

**`prop.sh`**: `qa:prop`. Runs every suite with the deterministic `ci` profile (500 examples, same cases every run), a 420 s timeout and a fresh data directory each. A suite that does not run fails the check.

**`propgate.py`**: compares findings with `tests/fixtures/quality/prop-findings.json` (base branch). New finding → `fail`. Known finding → `warn`. Writes result `prop` and `.qa/prop/report.json`.
Each baseline entry names a deferred target (method `prop`) and a `review_by` date. Expired entries are ignored; entries that no longer fail are reported as stale.

**`fuzz.sh [--minutes N]`**: `qa:fuzz`. Runs the same suites with the `fuzz` profile (random seed per run, recorded) until each suite's time box ends (default 30 min).
The corpus is the Hypothesis example database in `.qa/fuzz/db`, sealed with the `qa-corpus` key between runs. New findings go to `.qa/fuzz/crashes.json`. The console never names a suite.

**`advisory.py`**: reports each new fuzz crash as a private security advisory draft (`QA_ADVISORY_TOKEN`) plus a generic public issue labelled `qa:fuzz-triage`.
`--audit-closed` reopens triage issues closed without a `Reason:` line and a `GHSA-` id. `--dry-run` and `--self-test` work offline.

### DAST (User Story 2)

**`dast.sh passive|active [--target URL]`**: `qa:dast` and `qa:dast:active`. Builds the image from the checkout and boots it as `app` on a `docker network create --internal` network (no route out).
Then it runs, in order: `openapi.py`, `dast_seed.py`, `dast_authz.py`, `dast_ws.py`, the ZAP plan, `apicontract.sh` and `dastgate.py`.
Any `--target` other than the built-in app container exits 2 (FR-012). On `main` and tags it needs `QA_CORPUS_KEY` and seals `.qa/dast/` (FR-039).
Active depth runs one pass per account (anon, Owner, Viewer), time-boxed from `QA_DAST_DEADLINE`, with a fresh step-up window per pass.
Local reuse of a built image: `QA_DAST_IMAGE=<tag>`. The helper container uses the product's Python base image. Rootless Docker is detected.

**`openapi.py`**: writes `app.openapi()` and the route inventory (`routes.json`, the SC-003 denominator, plus the built-in role permissions) without starting a server.

**`dast_seed.py <url> [--renew]`**: creates the Owner (setup token, TOTP) and a Viewer bound to folder `qa-viewer` (TOTP), two hosts (one visible to the Viewer, one not), a snippet and a token, and opens step-up windows.
Writes `.qa/dast/seed.json` (mode 0600, removed at the end of the run). `--renew` reopens the step-up windows. Standard library only.

**`dast_authz.py <url>`**: BOLA (the Owner's hidden host must answer like a missing host), BFLA (missing permissions refused), list routes (no Owner data in the Viewer's view), mass assignment and secret-field exposure. Any 2xx where a refusal is expected is high.

**`dast_ws.py <url>`**: unauthenticated, cross-origin and foreign-object upgrades, plus oversized and malformed frames, on every WebSocket route. Raw socket, standard library only.

**`apicontract.sh passive|active`**: Schemathesis per account, inside the helper container. Passive: GET and HEAD, 1 minute per account. Active: every method, deterministic, seed recorded.

**`dastgate.py --depth passive|active`**: applies the suppressions and the contract baseline (base branch), counts findings, computes route and WebSocket coverage, and writes result `dast`.
Active depth fails on any open high, an authorization high or an unbaselined server error. `--self-test` must fail the planted vulnerable fixture.
Baseline entries (`tests/fixtures/quality/api-contract-baseline.json`) each name a deferred target and a `review_by` date. An expired entry is ignored, so its failure counts again. A bad entry fails the run. Entries that no longer fail are reported as stale: remove them.

**`zap/passive.yaml`, `zap/active.yaml`**: ZAP Automation Framework plans. Image pinned by digest in `dast.sh`.

**`gate.py`**: the release gate on `v*` tags. Fails on a failed or missing `dast` result, a failed `sql` result, or any open `qa:fuzz-triage` issue.

### Mutation testing (User Story 4)

**`mut.sh [module ...]`**: `qa:mut`. Mutates the modules in `mut-modules.json` with Cosmic Ray (default: all four).
All work happens in a `git worktree` of HEAD under `$RUNNER_TEMP` (or a temp dir). A trap removes it on every exit, so `git status` stays clean. Commit first: uncommitted changes are not mutated.
Per module: the mapped suites must pass unmutated, then `init`, `mutgate.py prep`, `exec` inside the module's time budget and `mutgate.py dump`.
Each mutant runs the suites fastest first, each with a fresh `WEBTERM_DATA_DIR` and a 30 s timeout (`QA_MUT_SUITE_TIMEOUT`). The first failing suite kills the mutant; a hang counts as killed.
`QA_MUT_WORKERS` parallel sessions (default: CPU count, at most 4), each in its own worktree, take disjoint shards of the week's slice. The Cosmic Ray `http` distributor is not used: its worker is unauthenticated and binds every interface.
Local sample: `QA_MUT_WORKERS=8 QA_MUT_MINUTES=20 sh scripts/quality/mut.sh gateway/app/authz.py`. Mutants past the cap count as "not reached". A stop signal ends every session and exits 143.

**`mut-modules.json`**: module → suites, extra property suites (`props`), minutes and `slices`.
A large module is split into stable slices (hash of operator, source line and occurrence). Week W runs slice W mod N, so `authz.py` (2212 mutants) is fully covered every 2 weeks.

**`mutgate.py prep|dump|gate`**: `prep` skips known equivalents and other slices; `dump` writes `.qa/mut/<module>.jsonl` with the diff of each mutant.
`gate` computes `score = killed / (killed + survived)` and the SC-006 score without deferred survivors, and compares with `mutation-baseline.json` (base branch).
Result `mut` is `warn` on a drop, a module not run or no baseline; never `fail` (FR-027). With `GH_TOKEN` and a drop it opens or updates one `qa:mutation` issue per module: file, line and operator only. The diffs stay in the `mut` artifact (14 days).

**`mutation-equivalents.json`**: `{file, operator, line_sha, occurrence, reason}`. `line_sha` is the SHA-256 of the stripped source line, so line moves keep the entry.

### Formal models (User Story 5)

**`formal.sh [--deep]`**: `qa:formal`. Runs TLC on each `tests/formal/<protocol>/`: `MC.cfg` must hold and `Broken.cfg` must be caught by an invariant violation (FR-026). `--deep` uses `MC-deep.cfg`.
The jar is `tla2tools.jar` v1.7.4, verified against the SHA-256 in the script before every use and cached in `~/.cache/evershell-qa` (`QA_FORMAL_CACHE`). Java 17+ comes from `QA_JAVA` or `java` (CI: Temurin 21).
Writes `.qa/formal/report.json` (`{protocol, states, distinct, depth, seconds, mc, broken}`), one TLC log per run with the counterexample trace, and result `formal` or `formal-deep`.

| Model | Safety property | Guard removed by `Broken.cfg` |
|---|---|---|
| `session` | no session has two owners at once | `BUG_NO_OWNER_CHECK`: attach without the owner check |
| `stepup` | no privileged action under an expired or foreign grant (INV-04) | `BUG_SKIP_EXPIRY`: window limits not checked |
| `fencing` | at most one gateway serves the volume (Factor 6) | `BUG_NO_FENCE_TOKEN`: no owner and mode check before flock |
| `supersede` | a superseded agent connection never receives input | `BUG_LATE_SUPERSEDE`: hubs not detached at supersede |
| `shares` | no access after revocation is committed (INV-05) | `BUG_STALE_GRANT`: no epoch re-check before a chunk |

Each `.tla` header names its design document, its invariants, its bounds and its simplifications (FR-024).
A counterexample against the current design is a finding: it goes to `deferred-targets.json` (method `formal`), never into a product fix here (FR-031). E.g. `fencing/Finding.cfg`, which `formal.sh` does not run.

### SQL placement, table ownership and configuration home (User Story 6)

**`sql.sh`**: `qa:sql`. Needs Semgrep 1.189.0 (exit 2 otherwise).
Scans `gateway/`, `agent/`, `frontend/src/`, `scripts/`, `deploy/` and the root `*.sh` kit scripts with the local rules in `semgrep/sql.yml` (`--metrics=off`, never `--config auto`).
Then it writes a per-file grep count of database calls, runs `sqlgate.py`, then `sqlowners.py`. About 20 s.

**`semgrep/sql.yml`**: three rules.
- `sql-call`: a database call (`execute`, `fetchone`, …).
- `sql-text`: a string literal that starts like an SQL statement, e.g. `"SELECT id FROM hosts"`. Python is matched by AST; TypeScript and shell by text.
- `sql-formatted`: SQL text built with an f-string, `%`, `.format` or `+`.

**`sqlgate.py`**: the blocking gate, result `sql`.
- Each site is labelled from `tests/fixtures/quality/sql-homes.json`: in home, outside home or formatted. An exclusive home (`conntypes`) claims its column wherever it appears.
- Outside-home and formatted sites must be in `sql-baseline.json`, keyed by file, rule, line hash and occurrence. A new one fails; an unused entry is stale (warn).
- An entry with `defect: true` needs a Deferred target (method `sql`), target `file:rule:line_sha[:12]:occurrence`.
- Cross-check (SC-011): grep and Semgrep must count the same calls per file. A difference exits 2.
- Writes `.qa/sql/sites.json` (artifact). The log gets counts only.
- `--self-test` runs `tests/fixtures/quality/sql-selftest/` (outside → 1, formatted → 1, clean → 0). The cases are copied to a temp folder, because Semgrep skips `tests/` folders.

**`sqlowners.py`**: the table-ownership report, result `sql-owners`, never `fail` (FR-056).
- Parses each `sql-text` site with sqlglot (SQLite dialect) and compares each write with `tests/fixtures/quality/sql-owners.json`.
- Findings: `foreign-write`, `unowned`, `unparsed`, in `.qa/sql/owners.json`.
- Exit 2 if fewer than 95% of SQL texts parse (SC-012). Text built in pieces, e.g. `"SELECT … WHERE " + q`, counts as unparsed.
- `--propose` prints the writes per table and module, to review the map.

**`config.sh`**: `qa:config`. Needs ruff 0.17.7 (exit 2 otherwise). Runs `confgate.py`. Under 1 s.

**`ruff-config.toml`**: QA-only. Bans `os.environ`, `os.getenv` and their variants outside `gateway/app/config.py` (TID251). It does not change the repo's own lint.

**`confgate.py`**: the blocking gate, result `config`.
- Each environment read outside `config.py` must be in `config-baseline.json` (file, line hash, occurrence). Each entry names a Deferred target (method `config`).
- Every name passed to `_str`, `_num` or `_secret` must be in `docs/CONFIGURATION.md` and in `.env.example` or `.env.prod.example`, unless `config-homes.json` exempts it with a reason.
- Writes `.qa/sql/config.json` (artifact).
- `--self-test` runs `tests/fixtures/quality/config-selftest/` (outside, alias, undoc → 1; clean → 0).

The CI job `sql` runs both self-tests, `sql.sh` and `config.sh`, and uploads the artifact `sql` (14 days).
`deferred-targets.json` is read from the working tree. Every baseline comes from the base branch, so a PR cannot add a baselined entry for its own run.

### QA report (spec 002)

**`report.sh`**: `qa:report`, the last step of `task qa`. Runs `report.py`, then `report_check.py`. About 1 s.

**`report.py`**: builds one public-safe report per run from the results and detail files in `.qa/`.
- Inputs: `qa-result-*.json`, the detail files of [data-model.md](../../specs/002-qa-report/data-model.md) "Detail files", and `.qa/report-main/report.json` for the comparison. Never per-suite prop files, `*.jsonl`, TLC logs, `semgrep.json` or sealed data.
- Outputs in `.qa/report/`: `report.json` (the data), `report.md`, `report.html` (one file, no script, link, image or font) and `comment.md` (PR comment, at most 65 000 bytes).
- Allowlist: every value must match [report-data.schema.json](../../specs/002-qa-report/contracts/report-data.schema.json) and pass the secret patterns (tokens, URLs, assignments, addresses, diff hunks, stack traces, TLC traces, absolute paths).
  A refused value becomes `[withheld]` and is counted. Any count above 0 fails the build before a file is written.
- A missing or malformed detail file gives "Detail not available" for that section. An invalid result gives an overview row "invalid result".
- Options: `--dir`, `--workflow qa|qa-weekly`, `--out`.
- `--self-test` builds `tests/fixtures/quality/report-selftest/` (synthetic only) and compares it with `expected.json`, then checks the comparison with a main report.
- `--cross-check DIR` compares every overview figure and section total with the results and detail files in `DIR` (SC-003).
- Exit 0 built · 1 withheld value or difference · 2 bad input.

**`report_check.py`**: the leak check (FR-016). Plants 10 secret-like values in the self-test inputs in 4 ways: result strings, detail strings, every detail value, unknown fields.
Each build must leave no planted value in any output. Prints counts only. Exit 1 on a leak.

**`report_fetch.sh <workflow file> [report-main|report-weekly]`**: downloads `qa-report` of the latest successful run of that workflow on `main`, excluding the current run, into `.qa/<folder>/`.
The `qa` report job fetches both: `qa.yml` for the comparison, `qa-weekly.yml` for the "Latest weekly run" block (stale after 8 days).
Needs `GH_TOKEN` with `actions: read`. Without it, or without a report, it writes a short reason and exits 0.

**`deps_report.py`**: reads the JSON of the three weekly dependency scans (pip-audit, npm audit, Trivy) in `.qa/deps/`. Writes `.qa/deps/report.json` (package, version, severity, fixed version) and result `deps`: `fail` on a critical or high finding. pip-audit rates nothing, so its findings are `unknown`.
Every report opens with a Summary and a "What needs fixing" table (FR-021). Its rows come from the `priority`, `kind`, `problem` and `fix` fields of `tests/fixtures/quality/deferred-targets.json`. To add a known problem, add a deferred target with these four fields.

`--pip-ignore-args` prints `--ignore-vuln` arguments for the reviewed entries of `tests/fixtures/quality/deps-suppressions.json` (read from the base branch, FR-020). Each entry needs ecosystem `pip`, package, advisory id, a reason (20+ characters), a reviewer, `added` and `review_by`. A malformed file exits 2. An entry past `review_by` is not applied, so the scan fails again until someone reviews it.

The CI job `report` ("Quality report") runs in `qa` and `qa-weekly` after every method job, also when they fail. It uploads `qa-report` (14 days) and is not a required check. The weekly job also writes the open `qa:fuzz-triage` issue numbers to `.qa/fuzz/triage.json`.
The job `report-comment` posts or updates one comment, marked `<!-- qa-report -->`, on PRs from this repository. It has `pull-requests: write` only and checks out no code.

### SAST and SCA (spec 003)

**`sast.sh`**: `qa:sast`. Checks the pinned Bandit and Semgrep, runs `sastgate.py --scan`, then `sast_html.py`.
`QA_SAST_ROOT=<dir>` scans another tree with the same layout (`gateway/app`, `agent`, `frontend/src`), e.g. the plants.
Exit 0 pass/warn, 1 new high/medium, 2 tool missing or bad baseline.

**`sastgate.py --scan | --write-baseline | --self-test`**: runs both scanners in a private temp folder, maps severity (Bandit severity × confidence, research R2), keys each finding as `tool:rule:file:sha12:occurrence` and applies `sast-config.json` and `sast-baseline.json` from the base branch.
Writes result `sast` and `.qa/sast/report.json` (counts per rule and file). Locally only, also `.qa/sast/findings.json` (lines and code).
`--write-baseline` writes every current finding as "pre-existing, not yet triaged", review in 90 days.
`--self-test` scans `tests/fixtures/quality/sast-plants/` (copied to a temp root: Semgrep skips folders named `tests`).

**`sast_html.py`**: `.qa/sast/sast-report.html` from `findings.json`. Writes nothing when `GITHUB_ACTIONS=true`.

**`sast_check.py`**: CI leak check. Plants a finding at line 4242 with a canary word, runs `sast.sh` in CI mode and fails if any output holds the line number or the canary.

**`semgrep/security.yml`**: the 12 project rules. Each has `metadata.class`, `metadata.severity` and `metadata.fix`. `metadata.only_under` limits a rule to a folder (the gate applies it).

**`sca.sh`**: `qa:sca`. pip-audit (`--no-deps`) on `gateway/requirements.lock`, `npm audit --omit=dev` and a full `npm audit` (build tools, ecosystem `npm-dev`, warn only) in `frontend/`, and with `QA_SCA_IMAGE=1` a `docker build` of the checkout scanned by the pinned Trivy (from a saved image file). Without `QA_SCA_IMAGE=1` it scans the published upstream image (`QA_SCA_UPSTREAM_IMAGE`, default `ghcr.io/sm26449/webterm:latest`; `QA_SCA_UPSTREAM=0` skips it), warn only. Raw outputs go to `.qa/sca/scan/`.

**`scagate.py --scan-dir DIR | --self-test`**: parses the three outputs, looks up pip severities in OSV (one query per id; unreachable means `unknown`, counted as high when a fix exists), applies `sca-suppressions.json` from the base branch (the `deps_report.suppressions()` checks, with ecosystems `pip`, `npm`, `npm-dev`, `image`), and writes result `sca`, `.qa/sca/report.json` and `.qa/sca/sca-report.html`.

**`glance.py [--dir .qa] [--report .qa/report/report.json]`**: the "Quality at a glance" block for the CI run summary: checks by status, test coverage, test strength and open problems by source and priority. Numbers, fixed labels and check names only (`sum_check.py` plants secrets to prove it). Appends to `$GITHUB_STEP_SUMMARY`; always exits 0.
