# Quality checks

This guide explains the QA methods that test EverShell: what each one answers, how to run it, how to read its report, and how to handle a finding.
Spec: [specs/001-testing-methods-upgrade](../specs/001-testing-methods-upgrade/spec.md). Script details: [scripts/quality/README.md](../scripts/quality/README.md).

**These methods test the product. They never change it.**
A finding is recorded in a report, a baseline or a deferred target. The fix ships in a separate change, with its regression test.

## Where the checks run

| Workflow | When | Jobs |
|---|---|---|
| `qa` | every PR to `main`, push to `main`, `v*` tags, manual on `main` | coverage (backend, frontend), property tests, formal models, SQL and config, live app security scan, release gate (tags), summary |
| `qa-weekly` | Monday 04:23 UTC, manual on `main` | dependency vulnerabilities, fuzzing, fuzz triage audit, mutation testing, deep formal models, summary |

Each run ends with one **summary table** on the run page: one row per check, at most 15 lines.

| Column | Meaning |
|---|---|
| Status | ✅ pass · ⚠️ warn (look at it, does not block) · ❌ fail (blocks) |
| Result | counts only, e.g. "0 new · 111 baselined · 2473 sites" |
| Report | the artifact that holds the detail, or "sealed" |

Logs and the summary hold progress and counts only. Detail goes to artifacts. Fuzz inputs are sealed. The DAST and SCA reports are plain HTML artifacts. SAST lines and code stay local.

## Run the checks locally

1. Install the QA pins once: `./.venv/bin/pip install --require-hashes -r scripts/quality/requirements.txt`.
2. Run `task qa` for the fast per-change checks (no DAST).
3. Run `task qa:sum` to print the summary table.

Without go-task, run the script that each task names in `Taskfile.yml`, e.g. `sh scripts/quality/sql.sh`.
Results go to `.qa/qa-result-<method>.json`. Detail goes to `.qa/<method>/`.

## The methods

### Coverage (`task qa:cov`, jobs "Backend test coverage" and "Frontend test coverage")

- **Answers:** which product lines and branches the existing tests run.
- **Runs:** `scripts/quality/cov.sh`. It runs the hermetic suite under coverage.py and Vitest with v8 coverage.
- **Read:** line and branch figures for gateway and frontend. The host agent figure is reported, never gated.
- **Fails when:** a figure drops more than 0.5 points below `tests/fixtures/quality/coverage-baseline.json`.
- **Handle a drop:** add tests for the uncovered code. If the drop is accepted, a maintainer updates the baseline in its own PR.

### Property tests (`task qa:prop`, job "Property-based tests")

- **Answers:** do parsers and validators hold their rules for generated inputs, not only hand-picked ones?
- **Runs:** `scripts/quality/prop.sh`. 7 Hypothesis suites in `tests/prop/`, with a fixed profile (same cases every run).
- **Read:** `.qa/prop/report.json` and one file per suite, with the property, the exception type and the shrunk input.
- **Fails when:** a property fails that is not in `tests/fixtures/quality/prop-findings.json`.
- **Handle a finding:** confirm it is a real defect. Add it to `prop-findings.json` with a reason and a deferred target. Fix it in a separate change.

### Fuzzing (`task qa:fuzz`, weekly job "Fuzz testing")

- **Answers:** does a long random run find a crash, a hang or an unhandled exception?
- **Runs:** `scripts/quality/fuzz.sh`. The property suites with a random seed, 30 min per suite. The corpus is sealed between runs.
- **Read:** the public issue says only `fuzz: crash found, triage pending (#<id>)`. The input is in a private security advisory draft.
- **Blocks:** the next release, until a maintainer triages the `qa:fuzz-triage` issue.
- **Handle a crash:** triage within 7 days. Close the issue with a `Reason:` line and the `GHSA-` id of the advisory. The weekly triage audit reopens issues closed without them.

### Mutation testing (`task qa:mut`, weekly job "Mutation testing")

- **Answers:** do the tests notice when security code changes? A surviving mutant is a change that no test detects.
- **Runs:** `scripts/quality/mut.sh`. Cosmic Ray on the modules in `scripts/quality/mut-modules.json`, in a temporary git worktree.
- **Read:** the score per module (killed / (killed + survived)) and the `mut` artifact with the diff of each survivor.
- **Notifies, never blocks:** a score drop opens or updates one `qa:mutation` issue per module.
- **Handle a survivor:** add a test that kills it, or record it in `mutation-equivalents.json` with a reason, or defer it.

### Formal models (`task qa:formal`, jobs "Formal model checks" and weekly "deep")

- **Answers:** do the session, step-up, fencing, supersede and share protocols keep their safety rules in every reachable state?
- **Runs:** `scripts/quality/formal.sh`. TLC on `tests/formal/<protocol>/`. `MC.cfg` must hold; `Broken.cfg` (one guard removed) must be caught.
- **Read:** `.qa/formal/report.json` and one TLC log per run, with the counterexample trace.
- **Fails when:** a model breaks its invariant, or a broken model is not caught.
- **Handle a counterexample:** decide if the model or the design is wrong. A design finding goes to `deferred-targets.json` (method `formal`).

### Live app security scan (`task qa:dast`, job "Live app security scan")

- **Answers:** does the running app refuse cross-account access, missing permissions and malformed requests?
- **Runs:** `scripts/quality/dast.sh`. It builds the image from the checkout and runs it on an internal Docker network with no route out. Then the authorization probes, the WebSocket probes, ZAP and Schemathesis run against it.
- **Depth:** PRs run passive and report only. `main`, tags and manual runs with `depth=active` run the active scan. Every run uploads a plain `security-report.html` (artifact `security-scan`).
- **Fails when (active):** any open high, an authorization high or an unbaselined server error.
- **Handle a finding:** reproduce it on a local disposable instance (`task qa:dast:active`). A real one follows `SECURITY.md`. A false positive goes to `dast-suppressions.json` with a reason.

### Source code security, SAST (`task qa:sast`, job "Source code security (SAST)")

- **Answers:** does the code have known security bug patterns: injection, path traversal, unsafe deserialisation, weak crypto, hard-coded secrets, shell commands, XSS sinks?
- **Runs:** `scripts/quality/sast.sh`. Bandit on `gateway/app` and `agent/ptyd.py`, and 12 project Semgrep rules (`scripts/quality/semgrep/security.yml`) on `gateway/app`, `agent` and `frontend/src`. Offline. About 15 s.
- **Read locally:** `.qa/sast/sast-report.html` lists each finding with file, line, code, what is wrong and how to fix it.
- **Read in CI:** counts per rule and file only. Lines and code never leave your machine (spec 003 FR-016).
- **Fails when:** a new high or medium finding appears. A new low finding, a stale baseline entry or an overdue review warns.
- **Handle a finding:** fix the code. If the finding is safe, add its key to `tests/fixtures/quality/sast-baseline.json` with a reason, reviewer and review date. The gate reads the baseline from the base branch, so a PR cannot accept its own findings.

### Dependency vulnerabilities, product SCA (`task qa:sca`, job "Dependency vulnerabilities, product (SCA)")

- **Answers:** do the packages the product ships have known vulnerabilities?
- **Runs:** `scripts/quality/sca.sh`. pip-audit on `gateway/requirements.lock` (severity from OSV), `npm audit --omit=dev` on the frontend, and a full `npm audit` for the frontend build tools (vite, vitest, esbuild …), listed apart. On `main`, tags and the weekly run (`QA_SCA_IMAGE=1` locally) it also builds the product image and scans it with Trivy. Other runs scan the published upstream image (`ghcr.io/sm26449/webterm:latest`) instead; those advisories warn only, because that image is not the commit under test.
- **Read:** `.qa/sca/sca-report.html` (CI artifact `sca-report`, plain HTML): package, installed version, advisory, fixed version.
- **Fails when:** a critical or high advisory has a fixed version. Other advisories, any build-tool advisory, a scan that got no data ("not measured") and an expired suppression warn. Build tools never block: they do not ship, but they run on developer machines and in CI.
- **Handle a finding:** upgrade the package (for the image: rebuild on a patched base). If it cannot affect the product, add a reviewed entry to `tests/fixtures/quality/sca-suppressions.json`. An entry past its review date stops applying.

### SQL placement (`task qa:sql`, job "SQL placement and configuration home")

- **Answers:** is all SQL in its home module, and is SQL text never built from values?
- **Runs:** `scripts/quality/sql.sh`. Local Semgrep rules, offline, then `sqlgate.py`.
- **Read:** counts per status (in home, outside home, formatted, baselined, stale). Detail is in `.qa/sql/sites.json`.
- **Fails when:** a new outside-home or formatted site appears, or grep and Semgrep count different database calls.
- **Handle a site:** move the query to its home module, or bind the value with `?`. If the site is safe, add it to `sql-baseline.json` with a reason. If a value reaches the SQL text, set `defect: true` and add a deferred target.

### Table ownership (same task, report only)

- **Answers:** which modules write which tables, against the owner map in `tests/fixtures/quality/sql-owners.json`?
- **Read:** counts of foreign writes, unowned tables and unparsed statements. Detail is in `.qa/sql/owners.json`.
- **Never blocks.** Blocking needs table access moved to owner modules first, a product change.

### Configuration home (`task qa:config`, same job)

- **Answers:** is the environment read only in `gateway/app/config.py`, and is every variable documented?
- **Runs:** `scripts/quality/config.sh`. ruff rule TID251 with a QA-only config, then a doc-parity check.
- **Fails when:** a new environment read appears outside `config.py`, or a variable is missing from `docs/CONFIGURATION.md` and from both `.env` example files.
- **Handle a finding:** read the value through `config.py`, and document new variables. An accepted exception goes to `config-baseline.json` with a reason and a deferred target.

### Dependency vulnerabilities (weekly job)

- **Answers:** do the pinned QA tools have known vulnerabilities? The product's own packages are covered by SCA above.
- **Handle a finding:** update the pin and its hash in `scripts/quality/requirements.txt`.

## OWASP coverage

### OWASP Top 10:2025

| Category | Covered by | Notes |
|---|---|---|
| A01 Broken Access Control (incl. SSRF) | DAST authorization probes (BOLA, BFLA), Viewer pass, property tests (`netnames` SSRF), formal `shares` and `stepup` | Core focus |
| A02 Security Misconfiguration | ZAP passive and active rules (headers, cookies, CORS) | |
| A03 Software Supply Chain Failures | Existing pip-audit, npm audit and Trivy; pinned and hash-checked QA tools | QA dependencies scanned weekly |
| A04 Cryptographic Failures | Out of scope for DAST: Caddy or Traefik terminate TLS. Existing `keyring`, `signing` and `txformat` suites | |
| A05 Injection | ZAP active scan; property tests (`cmdguard`, `osc133`, CSV cells, paths); SQL placement check; existing CodeQL | |
| A06 Insecure Design | Formal models (5 protocols) | |
| A07 Authentication Failures | ZAP session and cookie rules. Existing `sec_*`, `totp` and `login_*` suites | Login routes are not scanned, for lockout safety |
| A08 Software or Data Integrity Failures | Existing agent signing and cosign checks; mutation testing on `signing.py` | |
| A09 Logging and Alerting Failures | Out of scope for DAST. Existing `audit_log` and `security_events` suites | |
| A10 Mishandling of Exceptional Conditions | Fuzzing (an unhandled exception is a crash); ZAP error-disclosure rules | |

### OWASP API Security Top 10:2023

| Category | Covered by |
|---|---|
| API1 BOLA, API5 BFLA | DAST cross-account replay |
| API2 Broken Authentication | Same as A07 |
| API3 Broken Object Property Level Authorization | DAST mass-assignment and field-exposure probes |
| API4 Unrestricted Resource Consumption | Out of scope for the scan (disposable instance, lockout safety). Existing `csrf_ratelimit`, `login_burst`, `share_ratelimit` and `agent_flood` suites |
| API6 Unrestricted Access to Sensitive Business Flows | Formal `shares` and `stepup`; Viewer pass |
| API7 SSRF | Property tests (`netnames.target_refused`); ZAP SSRF rules on forward, jump and backup endpoints |
| API8 Security Misconfiguration | Same as A02 |
| API9 Improper Inventory Management | DAST "unknown inventory" report: spidered paths that the route matrix does not list |
| API10 Unsafe Consumption of APIs | Out of scope: the scanned flows call no third-party API. Existing `oidc` and `cloud_backup` suites |

## Findings and fix times

- A security finding follows [SECURITY.md](../SECURITY.md): acknowledgement within 7 days, assessment within 30 days.
- A `qa:fuzz-triage` issue is triaged within 7 days.
- Once a finding is assessed, fix it within these targets:

| Severity | Fix within |
|---|---|
| Critical | 7 days |
| High | 30 days |
| Medium | 90 days |
| Low, informational | when convenient, or suppress with a reason |

- Every baseline, suppression and equivalent entry has a reason of 20 characters or more.
- A gate reads its baseline from the base branch. A change to a baseline takes effect only after it merges, so a PR cannot loosen its own gate.
- Known defects that are not fixed yet are listed in `tests/fixtures/quality/deferred-targets.json`.

## Secrets

Two repository secrets serve the QA workflows. PR jobs never get them.

### `QA_CORPUS_KEY`

- **Use:** seals the fuzz corpus and the active DAST reports. Each use derives its own key (HKDF, labels `qa-corpus` and `qa-dast`).
- **Create:** `openssl rand -base64 32` (32 random bytes). Paste the output as the secret value. Do not store it anywhere else.
- **Rotate:** once a year, or at once on a suspected leak.
- **After rotation:** older sealed data can no longer be opened. Discard it; do not re-seal it.
- **If missing:** the jobs that need it fail with exit 2. They never fall back to plain output.

### `QA_ADVISORY_TOKEN`

- **Use:** the weekly fuzz job opens private security advisory drafts with it. Only the report step gets it.
- **Create:** a fine-grained personal access token for this repository only, with only *Repository security advisories: write*, expiring in 90 days or less.
- **Rotate:** before it expires. A named maintainer owns the rotation.

Setup steps for maintainers: [settings.md](../specs/001-testing-methods-upgrade/checklists/settings.md).

## Retention

| Data | Kept |
|---|---|
| Plain artifacts (coverage, prop, mut, formal, sql, results) | 14 days |
| Sealed artifacts (active DAST report, fuzz corpus) | 30 days |
| Fuzz corpus cache | replaced every run |

## Release checklist

Before you announce a release:

1. Push the `v*` tag.
2. Wait for the `qa` run on the tag. The job "Release gate" must be green.
3. The gate fails on a failed or missing DAST result, a failed SQL result, or an open `qa:fuzz-triage` issue.
4. If the gate fails, do not announce. Fix or triage first, then tag again.

### Known gap: release blocking is soft (D1)

`docker-publish.yml` does not wait for `qa / Release gate` yet, so the image can publish before the gate ends.
Until that changes, this checklist is the only block.

- **Owner:** a repository maintainer.
- **Exit condition:** `docker-publish` on `v*` waits for the release gate to succeed. This needs an edit to an existing workflow, done as its own change.
