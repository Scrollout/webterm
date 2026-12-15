# Feature Specification: SAST and SCA testing methods

**Feature Branch**: `003-sast-sca`

**Created**: 2026-12-15

**Status**: Draft

**Input**: User description: "SAST and SCA as QA testing methods, built the same way as DAST (spec 001): a local task (`task qa:sast`, `task qa:sca`), a gate script with pass/warn/fail, a result file through result.py, a section in the QA report and rows in the findings report (spec 002), and reviewed baselines/suppressions read from the base branch. SAST: a security ruleset (not architecture rules) over gateway/, agent/ and frontend/src, run offline with tools already pinned where possible (Semgrep, local rules only, metrics off); finds injection, path traversal, unsafe deserialisation, weak crypto, hard-coded secrets, unsafe subprocess and XSS sinks; new findings fail, known ones need a reviewed baseline entry. SCA: known vulnerabilities in the PRODUCT dependencies — gateway/requirements.lock (pip-audit), frontend/package-lock.json (npm audit, shipped deps), and the built product image (Trivy); critical/high with a fix fail, others warn; reviewed suppressions with a review date (like deps-suppressions.json). Runs on every PR (SAST, SCA on lock files) and on main; the image scan may be main/weekly only. Reports are plain (not sealed), like the security-report.html. Must not change product code; tests only report."

## Context

The QA suite tests the running app (DAST) but not the source code or the shipped dependencies.

- Source code: the only static checks are architecture rules (where SQL lives, where settings are read). Nothing looks for security bugs in the code.
- Dependencies: the QA dependency scan covers the QA tools only. The product's own packages and image are not checked by the QA suite.

This feature adds two methods that work like DAST: one command, one gate, one result, one report section and rows in the findings report.

## Clarifications

### Session 2026-12-15

- Q: Should the SAST and SCA finding reports be plain artifacts on the public repository, as for DAST, or kept private? → A: SCA plain; the SAST HTML report is written locally only, and CI shows SAST counts per rule and file (no line or snippet) in the public report.
- Q: Where should the SAST security rules come from? → A: A pinned Python security scanner (Bandit) for the gateway and agent, plus about 10 project-written rules on the already pinned Semgrep for frontend XSS sinks and EverShell-specific patterns.
- Q: When SAST first runs on the existing code and finds many old issues, how should those be handled? → A: Baseline every existing finding at once, marked "pre-existing, not yet triaged", with a 90-day review date; only new findings fail; every baseline entry stays listed in the findings report.
- Q: Dependabot lists 31 alerts but SCA shows none on a PR. Should SCA cover the frontend build tools? → A: Yes, as a separate warn-only "build tool" scan (FR-009a); shipped packages keep the fail rule. The 6 QA-tool alerts stay with the weekly `deps` check.
- Q: PRs scan no image. Can SCA use the published upstream image when this repository has none? → A: Yes (FR-009b): Trivy scans `ghcr.io/sm26449/webterm:latest` when no image is built; warn only, since it is not this commit.
- Q: Should CI show one aggregate summary with test coverage? → A: Yes (FR-021a): a "Quality at a glance" block in the run summary with check counts, coverage, test strength and open problems by source and priority; numbers and fixed labels only.
- Q: Should the baselines keep the pre-existing findings? → A: No (2026-12-15, after merge): the SAST, SQL, config and API contract baselines are emptied, so every existing finding fails until it is fixed or re-added with a reviewed reason. FR-006a described the first baseline only. The coverage baseline is reset to the current CI figures.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find security bugs in the source code (Priority: P1)

A developer opens a pull request. The SAST check reads the product source and reports each security bug pattern: file, line, rule and a plain explanation with the fix. A new finding fails the check. A known finding that a maintainer has reviewed does not fail it.

**Why this priority**: Code-level bugs (injection, path traversal, unsafe commands) are the main risk in a product that runs shells for other machines. DAST reaches only the routes it can call; SAST reads every line.

**Independent Test**: Add a file with a planted unsafe pattern (e.g. a shell command built from user input) to a scratch branch. Run the SAST command. Confirm it fails and names the file, line and rule. Remove the file. Confirm it passes.

**Acceptance Scenarios**:

1. **Given** the current `main` with a reviewed baseline, **When** a developer runs the SAST command locally, **Then** it ends in under 5 minutes with pass or warn, and lists every finding with file, line, rule, severity and fix.
2. **Given** a pull request that adds one new unsafe pattern, **When** the PR check runs, **Then** the check fails and the report names the new finding first.
3. **Given** a pull request that adds a baseline entry for its own new finding, **When** the PR check runs, **Then** the entry is ignored, because baselines are read from the base branch.
4. **Given** a baseline entry whose finding no longer exists, **When** the check runs, **Then** the check warns and names the entry to remove.

---

### User Story 2 - Find vulnerable dependencies in what we ship (Priority: P1)

A maintainer wants to know if any package that ships with EverShell has a known vulnerability. The SCA check reads the backend lock file, the frontend lock file (shipped packages only) and, on `main`, the built product image. It lists each vulnerable package: name, version, advisory, severity and the version that fixes it.

**Why this priority**: The constitution requires vulnerable shipped dependencies to be fixed or excepted before a release, but no check enforces it today.

**Independent Test**: In a scratch branch, pin one backend package to a version with a known high advisory. Run the SCA command. Confirm it fails and names the package, advisory and fixed version.

**Acceptance Scenarios**:

1. **Given** the current lock files, **When** a developer runs the SCA command locally, **Then** it lists every advisory with package, version, severity and fixed version.
2. **Given** a critical or high advisory that has a fixed version, **When** the check runs, **Then** the check fails.
3. **Given** an advisory with no fixed version, or of medium or low severity, **When** the check runs, **Then** the check warns and does not fail.
4. **Given** a reviewed suppression with a reason and a future review date, **When** the check runs, **Then** that advisory is listed as suppressed and does not fail the check.
5. **Given** a suppression past its review date, **When** the check runs, **Then** the suppression is not applied.
6. **Given** a run on `main`, **When** the check runs, **Then** it also scans the built product image (operating-system packages included).

---

### User Story 3 - Read and discuss the results in the report (Priority: P2)

A maintainer opens the QA report and the findings report of a run. SAST and SCA each have a section. Every open SAST and SCA finding appears in "Findings to fix" with priority, where, impact and fix, next to the DAST findings.

**Why this priority**: The value of the checks is the list of things to fix. Without the report, findings stay in tool output that nobody reads.

**Independent Test**: Run both methods and build the report. Confirm both sections exist and that each open finding appears once in the findings report.

**Acceptance Scenarios**:

1. **Given** a run with SAST and SCA results, **When** the report is built, **Then** the findings report lists every open SCA finding with package and version, and every open SAST rule and file with its count.
2. **Given** a CI run, **When** a maintainer downloads the security artifact, **Then** it holds the plain SCA HTML report, and the public report shows SAST counts per rule and file without lines.
3. **Given** a local run, **When** the developer runs the SAST command, **Then** it writes the full SAST HTML report with file, line and snippet.

---

### Edge Cases

- The vulnerability database cannot be reached (offline or outage): the SCA check warns "not measured" and does not pass silently.
- A rule produces many matches on one generated or vendored file: excluded paths are listed in one reviewed file, not in the rules.
- A finding moves to another line after an unrelated edit: the baseline still matches it (the match does not depend on the line number alone).
- A frontend package is used only to build or test: it is not counted as shipped.
- The product image cannot be built: the image scan reports "not run" with the reason; the lock-file scans still run.
- A secret-like test value in a test fixture: tests and fixtures are outside the SAST scope, or carry a reviewed baseline entry.

## Requirements *(mandatory)*

### Functional Requirements

**SAST**

- **FR-001**: The project MUST provide one local command for SAST. It MUST run without network access and without sending code or metrics anywhere.
- **FR-002**: SAST MUST scan the product source: the gateway, the host agent and the frontend source. It MUST NOT scan tests, fixtures, QA scripts or third-party code.
- **FR-003**: SAST MUST look for at least these classes: command and SQL injection, path traversal, unsafe deserialisation, weak cryptography and randomness, hard-coded secrets, unsafe subprocess and shell use, and cross-site scripting sinks in the frontend.
- **FR-003a**: Python code MUST be checked by one pinned, offline Python security scanner. The frontend and project-specific patterns MUST be checked by project-written rules on the static search tool already pinned by spec 001. No rule set is downloaded at run time.
- **FR-004**: Each SAST finding MUST carry file, line, rule id, severity (high, medium, low), a one-line explanation and a fix.
- **FR-005**: A new finding of high or medium severity MUST fail the check. A new low finding MUST warn.
- **FR-006**: Known findings MUST be accepted only through a reviewed baseline file read from the base branch. Each entry MUST carry a reason (20 characters or more), a reviewer and a review date. A finding MUST match its entry even if unrelated lines move.
- **FR-006a**: The first baseline MUST hold every finding on `main` at the time the gate turns on, each marked "pre-existing, not yet triaged" with a review date 90 days later. These entries MUST appear in the findings report until fixed or given a reviewed reason. An entry past its review date MUST make the check warn.
- **FR-007**: A baseline entry that matches no finding MUST make the check warn and name the entry.

**SCA**

- **FR-008**: The project MUST provide one local command for SCA.
- **FR-009**: SCA MUST check the backend lock file, the frontend lock file (shipped packages only) and, on `main`, tags and the weekly run, the built product image including its operating-system packages.
- **FR-009a**: SCA MUST also check the frontend build tools (packages that only the frontend lock file's development scope holds) and list them apart, as "build tool". They MUST NOT fail the check: an open build-tool advisory warns.
- **FR-010**: Each SCA finding MUST carry ecosystem, package, installed version, advisory id, severity and the fixed version (or "no fix").
- **FR-009b**: When a run does not build the product image (PRs, plain local runs), SCA MUST scan the published upstream image (`ghcr.io/sm26449/webterm:latest` by default) instead and say so. Its advisories MUST warn and never fail the check: that image is not the commit under test.
- **FR-011**: A critical or high advisory with a fixed version in a shipped package MUST fail the check. Other advisories, and every build-tool advisory (FR-009a), MUST warn.
- **FR-012**: Suppressions MUST work as for the QA tool scan (spec 002 FR-020): a reviewed file on the base branch, with reason, reviewer, date added and review date. An entry past its review date MUST NOT be applied.
- **FR-013**: If the vulnerability data cannot be fetched, the check MUST report "not measured" as a warning, never a pass.

**Common**

- **FR-014**: Each method MUST write one result through the shared result format, so the run summary and the release gate include it.
- **FR-015**: SAST and the lock-file SCA MUST run on every pull request and on `main`. The image scan MUST run on `main`, tags and the weekly run.
- **FR-021a**: CI MUST add one aggregate block to the run summary: checks by status, test coverage (backend, frontend, host agent), test strength, and open problems by source and priority. It MUST hold only numbers, fixed labels and check names.
- **FR-016**: SCA MUST produce a plain HTML report with every finding, uploaded as a run artifact; it MUST NOT be sealed.
  SAST MUST write its full HTML report (file, line, rule, explanation, fix) on the machine that runs it only. In CI, SAST MUST NOT upload or log a line number or a code snippet; the public report shows counts per rule and per file only.
- **FR-017**: The QA report MUST have a section per method. The findings report MUST list every open SCA finding in "Findings to fix", with priority, where, impact and fix. For SAST it MUST list open findings per rule and file, with the count, the fix and the local command that shows the lines.
- **FR-018**: The release gate MUST fail when SAST or SCA fails.
- **FR-019**: The methods MUST NOT change product code. New tools MUST be pinned with hashes or digests and justified (constitution IV); tools already pinned MUST be reused where they fit.
- **FR-020**: The PR job MUST NOT receive repository secrets.

### Key Entities

- **SAST finding**: file, line, rule id, class, severity, explanation, fix, match key (stable across line moves).
- **SAST baseline entry**: match key, rule id, file, reason, reviewer, added, review by.
- **SCA finding**: ecosystem (pip, npm, image OS), package, version, advisory id and aliases, severity, fixed version.
- **SCA suppression**: ecosystem, package, advisory id, reason, reviewer, added, review by.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A planted instance of each class in FR-003 (7 plants) is found; each fails the check and names the right file and line.
- **SC-002**: A planted high advisory in each lock file is found and fails the check; a planted medium advisory only warns.
- **SC-003**: SAST ends in 5 minutes or less and lock-file SCA in 3 minutes or less, locally and on a PR.
- **SC-004**: On the first run on `main`, the check passes or warns (every existing finding is in the baseline), and within 90 days every "pre-existing" entry is fixed or carries a reviewed reason.
- **SC-005**: A maintainer can name every open SCA finding and every open SAST rule and file, with how to fix it, from the findings report alone, in under 5 minutes.
- **SC-008**: No CI log or artifact of a SAST run contains a source line number or code snippet (checked with one planted finding).
- **SC-006**: A pull request cannot loosen its own check: a baseline or suppression added in the PR has no effect on that PR's result (tested with one planted entry).
- **SC-007**: No product file changes in this feature (scope check against `main` is empty for product paths).

## Assumptions

- The QA suite, result format, run summary, release gate and report from specs 001 and 002 are in place and reused.
- Constitution 3.0.0 (2026-12-15) removed the private-reporting rule from Principle I. SAST line detail stays local by the maintainer's choice (Clarifications 2026-12-15), not by constitution rule.
- The existing GitHub-side tools (CodeQL, the release pip-audit, the weekly security-scan workflow, Dependabot) stay as they are. This feature does not replace them.
- Online vulnerability databases are reachable from CI and from developer machines; offline runs report "not measured".
- Product fixes for the findings are separate changes, outside this feature.
