# Research: SAST and SCA testing methods

Measured on 2026-12-15 against `main` at 9b38d59.

## R1 Python scanner: Bandit 1.9.4

- **Decision:** Bandit 1.9.4, hash-pinned in `scripts/quality/requirements.txt` with a `# why:` line. Run offline: `bandit -r gateway/app agent/ptyd.py -f json`.
- **Rationale:** Apache 2.0, offline, built for Python security, covers FR-003 classes for Python: injection (B602–B609, B608 SQL), path and URL (B310), deserialisation (B301, B403, B506), weak crypto and randomness (B303, B311, B324, B413), hard-coded secrets (B105–B107), subprocess (B602–B607), insecure protocols (B401, B402).
- **Dependencies:** PyYAML, stevedore, rich, Pygments, markdown-it-py, mdurl. All are already pinned in the QA requirements (via Semgrep). Only `bandit` is new.
- **Measured:** 5.1 s for 80 408 lines (`gateway/app` + `agent/ptyd.py`). 238 findings.
- **Alternatives:** Semgrep community rulesets (licence forbids redistribution in a public repo; many false alarms); project rules only (narrower, more upkeep). Rejected in Clarifications Q2.

## R2 Severity mapping (Bandit severity × confidence)

Bandit gives severity and confidence, each low/medium/high. Gate severity (FR-004, FR-005):

| Bandit severity | Confidence high/medium | Confidence low |
|---|---|---|
| High | high (fail) | medium (fail) |
| Medium | medium (fail) | low (warn) |
| Low | low (warn) | low (warn) |

- **Excluded tests:** B101 (`assert`) and B110 (`try/except/pass`, 96 findings). They are code quality, not security (FR-003). Listed in `tests/fixtures/quality/sast-config.json` with a reason.
- **Measured split today:** 3 high, 34 medium that fail (5 medium/high + 29 medium/medium), 201 that warn or are excluded.

## R3 Project rules: Semgrep (already pinned)

- **Decision:** about 12 rules in `scripts/quality/semgrep/security.yml`, run with `--metrics=off --config <file>`, offline, over `frontend/src` and project patterns in `gateway/app`.
- **Frontend (XSS sinks):** `dangerouslySetInnerHTML`, assignment to `innerHTML`/`outerHTML`, `document.write`, `eval`/`new Function`/string `setTimeout`, `window.open` without `noopener`, `location` assignment from a variable, `postMessage` with `"*"`.
- **Frontend (secrets and randomness):** string literals that look like keys or tokens (prefix and entropy rule); `Math.random()` used to build a token, id or nonce.
- **Project patterns:** a secret-named variable passed to a log call; `subprocess` with `shell=True` in the agent; `open()` or `Path()` on a value built from request data in a route module.
- Each rule has a planted positive and negative case in `tests/fixtures/quality/sast-plants/` (SC-001).

## R4 Baseline match key

- **Decision:** key = `tool:rule:file:sha256(normalised line text)[:12]:occurrence`, as `sql-baseline.json` does (spec 001). The key survives unrelated line moves (FR-006).
- First baseline: every finding at gate-on, reason `pre-existing, not yet triaged`, review by gate-on + 90 days (FR-006a).
- Read from the base branch with `basefile.py` (SC-006).

## R5 Lock-file SCA

- **pip:** `pip-audit --no-deps -r gateway/requirements.lock --format json` (the lock has hashes). pip-audit 2.10.1 is already used in `qa-weekly.yml`, installed by version without hashes. This feature adds it, with its dependencies, to the hash-pinned QA requirements (constitution IV), and `qa-weekly.yml` reuses that pin.
- **npm:** `npm audit --omit=dev --json` in `frontend/` (shipped packages only). npm comes with the runner's Node.
- **Measured today:** 0 advisories in both. Run time under 30 s each.
- pip-audit gives no severity: severity comes from the OSV record (`database_specific.severity`, CVSS) via one OSV query per advisory id. If OSV cannot be reached: severity `unknown`, counted as high when a fix exists (fail safe).

## R6 Image SCA

- **Decision:** Trivy, the digest already pinned in `qa-weekly.yml` and `security-scan.yml` (`aquasec/trivy@sha256:7cced7…`). On `main`, tags and the weekly run, the `sca` job builds the product image itself and scans it (FR-009, FR-015), so image findings are part of the one `sca` result and the release gate sees them (FR-011, FR-018).
- **Rejected:** scanning the image the DAST job builds. Images do not move between jobs, so that scan would produce a second result the gate never reads (analyze G2). The extra build costs a few runner minutes on `main` only.
- Output: `trivy image --format json --scanners vuln`. OS and language packages.

## R7 Gate rules and suppressions

- SCA fail: critical or high with a fixed version (FR-011). Warn: everything else, and "not measured" (FR-013).
- Suppressions: `tests/fixtures/quality/sca-suppressions.json`, same format and checks as `deps-suppressions.json` (spec 002 FR-020), plus ecosystem `npm` and `image`.

## R8 Where the detail goes

- SCA: `.qa/sca/sca-report.html` + JSON, uploaded in `security-scan` (plain).
- SAST: `.qa/sast/sast-report.html` with lines and snippets, written locally. In CI (`GITHUB_ACTIONS=true`) the script writes only counts per rule and file to `.qa/sast/report.json` and does not write the HTML or print lines (FR-016, SC-008). A leak check plants a finding and greps the CI outputs for its line number and snippet.
