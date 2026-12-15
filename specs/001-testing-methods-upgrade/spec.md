# Feature Specification: Testing Methods Upgrade

**Feature Branch**: `001-testing-methods-upgrade`

**Created**: 2026-12-14

**Status**: Draft

**Input**: User description: "Upgrade, elevate the existing testing methods with: Code coverage measurement, Dynamic security scanning (DAST), Property-based testing and fuzzing, Mutation testing, formal methods. We don't change the existing code."
Amendment (2026-12-14): "find a reliable verification tool that scans the code and reports if the sql is in the code or outside and include it in the spec"

## Context

EverShell already has a broad verification suite:

- About 190 hermetic backend test suites, grouped in one shared runner.
- Frontend unit tests.
- Browser end-to-end flows.
- An accessibility audit and a mobile audit.
- Static analysis, secret scanning and dependency vulnerability scanning.
- Signed-artifact checks.

This suite answers one question: "Does the behaviour we thought of still work?"
It does not answer five others:

- **Reach**: How much of the product do the tests exercise?
- **Strength**: Would the tests notice if the code were wrong?
- **Unforeseen input**: Does the product survive input nobody wrote a test for?
- **Design correctness**: Are the critical protocols correct in every possible order of events?
- **Data-access placement**: Is every SQL statement inside its declared home, and is it parameterised?

This feature adds six verification methods that answer those questions.
It adds them on top of the existing suite and does not change product behaviour.

## Clarifications

### Session 2026-12-14

- Q: Which DAST findings block a release? → A: High and critical only. Lower severities are reported, not blocking (FR-010).
- Q: Which protocols get formal models? → A: Session lifecycle, step-up grant and expiry, instance fencing, agent reconnect/supersede, share revocation (FR-023, SC-007).
- Q: What does a regression in a scheduled method do? → A: A new fuzzing crash blocks the next release until triage. A mutation score drop only notifies (FR-027).
- Q: What happens to a target that can be tested only after a code change? → A: Test only through existing interfaces. An unreachable target is recorded as a finding and deferred to a separate change (FR-001).
- Q: How are maintainers told about scheduled-run results in a public repository? → A: Fuzzing crash or hang → private security advisory draft, plus a generic public signal. Mutation drop → public issue (FR-017, FR-020).
- Q: When does the DAST scan run? → A: Every PR: passive scan, max 5 minutes, report only. Every push to `main` and every release tag: full active scan, blocking on high or critical (FR-009, FR-010).
- Q: Which accounts does the authenticated scan use, and does it pass step-up? → A: Two seeded accounts, one admin and one lowest-privilege role. Both have seeded TOTP and pass step-up (FR-009).
- Q: Is the host agent part of the coverage gate? → A: No. The agent gets its own reported figure, from the hermetic group plus the `local` group when run. The figure is not gated, and the gateway gate excludes the agent (FR-004a, FR-007).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See what the tests reach (Priority: P1)

A maintainer runs the test suite and gets a coverage report.
The report shows which parts of the gateway and frontend the tests execute, and which parts they never execute.
CI keeps the report for every change.
CI refuses a change that lowers overall coverage below the recorded baseline.

**Why this priority**: Coverage is the map for the other four methods.
It shows where property-based tests, mutation testing and formal models give the most value.
It also stops silent erosion of the existing suite.
It is the cheapest method and the fastest to deliver.

**Independent Test**: Run the standard local test command with coverage enabled.
Confirm that the command produces a per-module report and an overall percentage.
Then remove one test from a local copy and confirm that the coverage gate fails.

**Acceptance Scenarios**:

1. **Given** a clean checkout, **When** a contributor runs the documented coverage command, **Then** they receive a report for the gateway and a report for the frontend, each with per-file and overall figures.
2. **Given** a recorded baseline, **When** a change lowers overall coverage by more than the allowed tolerance, **Then** the CI gate fails and names the files that lost coverage.
3. **Given** a change that raises coverage, **When** it merges, **Then** a maintainer can raise the baseline in a deliberate, reviewed step.
4. **Given** the hermetic CI group, **When** coverage runs, **Then** the group stays hermetic: no real agent, tmux, sshd, browser or network.

---

### User Story 2 - Attack the running product (Priority: P2)

A security reviewer gets a dynamic security scan of the real container image that CI builds.
The scan runs against a running instance in CI, both unauthenticated and authenticated.
It probes the HTTP API, the WebSocket endpoints and the web UI for common web vulnerability classes.
Findings above the agreed severity block the release.
Accepted findings are recorded with a written reason.

**Why this priority**: Security comes first in the constitution.
The existing security tests check known attacks one at a time.
A dynamic scan finds classes of problems that nobody has written a test for yet, on the exact image that ships.

**Independent Test**: Start the CI-built image in a disposable environment.
Run the scan with the two seeded test accounts and confirm that it produces a findings report.
Plant a known-vulnerable test fixture and confirm that the gate fails on it.

**Acceptance Scenarios**:

1. **Given** a freshly built image on `main` or a release tag, **When** the full active scan runs, **Then** it covers unauthenticated routes and, with the seeded admin and lowest-privilege accounts, authenticated routes, step-up-protected routes and WebSockets.
2. **Given** an unsuppressed high or critical finding, **When** the full active scan completes, **Then** the release gate fails.
3. **Given** a pull request, **When** CI runs, **Then** a passive scan finishes within 5 minutes and reports its findings without blocking.
4. **Given** a finding that maintainers accept as a false positive or an accepted risk, **When** it is recorded in the reviewed suppression list with a reason, **Then** later scans do not fail on it.
5. **Given** any scan, **When** it runs, **Then** it targets only the disposable CI instance and never a production or third-party host.
6. **Given** a finding that is a real vulnerability, **When** it is found, **Then** its details are handled privately per `SECURITY.md`, not in a public log or issue.
7. **Given** the HTTP API contract generated from the code, **When** the contract test runs as each seeded account, **Then** every declared operation gets generated valid and invalid requests.
   A server error, or an invalid request accepted with success, is a finding.

---

### User Story 3 - Survive unforeseen input (Priority: P3)

A contributor writes property-based tests for code that parses or validates untrusted input.
Each test states a rule that must hold for all inputs, e.g. "parse then serialise returns the original" or "a rejected path never resolves outside its root".
The tool then generates many inputs to try to break the rule.
Separate fuzzing campaigns run longer on the same high-risk input handlers.
A minimal failing input is saved as a permanent regression case.

**Why this priority**: Most security fixes in the history of the product were in input handling.
Examples: paths, forward targets, headers, agent protocol frames, terminal escape sequences, MQTT payloads and imported CSV.
Example-based tests cover the cases the author imagined. Generated input covers the rest.

**Independent Test**: Add one property-based suite for a single input handler and run it in the hermetic CI group within its time budget.
Run one fuzzing campaign on the same handler and confirm that it produces a corpus and a report.

**Acceptance Scenarios**:

1. **Given** a property-based suite in the hermetic CI group, **When** it runs, **Then** it uses a fixed seed and a fixed input budget, so two runs on the same commit give the same result.
2. **Given** a property violation, **When** the tool finds it, **Then** it reports a minimal failing input, and the input is added to the suite as a permanent regression case.
3. **Given** the scheduled fuzzing campaign, **When** it runs, **Then** it exercises each high-risk input handler for its configured time, and it keeps its corpus between runs.
4. **Given** a fuzzing crash, hang or unhandled exception, **When** it occurs, **Then** a private security advisory draft holds the reproducing input, the public signal stays generic, and the next release is blocked until triage.

---

### User Story 4 - Prove the tests would notice (Priority: P4)

A maintainer runs mutation testing on selected security-critical modules.
The tool makes small deliberate faults in the code, e.g. flips a comparison or deletes a check.
It reports every fault the test suite fails to detect.
Each surviving fault is either covered by a new test or recorded as equivalent, with a reason.

**Why this priority**: Coverage shows that code ran, not that a test checked its result.
In access control, step-up and signature verification, a check that no test verifies is the same as no check.
Mutation testing is slow, so it runs on a schedule and on chosen modules, not on every change.

**Independent Test**: Run mutation testing on one module, e.g. the permission layer.
Confirm a report with the mutation score and a list of surviving mutants with locations.

**Acceptance Scenarios**:

1. **Given** the list of target modules, **When** the scheduled mutation run completes, **Then** it publishes a mutation score per module and a list of surviving mutants with file and line.
2. **Given** a surviving mutant, **When** a maintainer reviews it, **Then** it is either killed by a new or stronger test or recorded as equivalent, with a reason.
3. **Given** a target module whose score falls below its recorded baseline, **When** the run completes, **Then** a public issue for that module is opened or updated with the score and the surviving mutants.
4. **Given** a mutation run, **When** it executes, **Then** it never modifies the tracked source tree; all mutants exist only in a temporary copy.

---

### User Story 5 - Prove the critical protocols are correct (Priority: P5)

A maintainer writes formal models of the product's most critical stateful protocols.
A model checker explores every interleaving within stated bounds and confirms the stated safety properties.
Examples: "a session is never attached by two owners", "a revoked share never grants access", "a step-up grant never outlives its expiry".
Each model is linked to the `INV-NN` invariants it checks.
CI re-checks the models on every change to the models.

**Why this priority**: Tests check the orders of events someone ran.
Race conditions in session lifecycle, agent reconnect, step-up and instance fencing appear only in rare orders.
Formal models check all orders within bounds.
It is the most expensive method and needs the most specialised skill, so it comes last and covers few targets.

**Independent Test**: Write one model of one protocol, state its safety properties, and run the checker.
Confirm that it passes, and that a deliberately broken copy of the model fails with a counterexample trace.

**Acceptance Scenarios**:

1. **Given** a formal model and its properties, **When** the checker runs within the stated bounds, **Then** it either confirms every property or produces a step-by-step counterexample.
2. **Given** a model, **When** a reader opens it, **Then** it names the design document and the `INV-NN` invariants it covers, and it states which simplifications it makes compared with the code.
3. **Given** a change to a model, **When** CI runs, **Then** the model is re-checked, and a failure blocks the change.
4. **Given** a counterexample against the current design, **When** it is found, **Then** it is recorded as a finding for a separate fix, not fixed inside this feature.

---

### User Story 6 - Keep SQL in its home (Priority: P6)

The constitution gives SQL a home.
Schema and migrations live in the database module.
Queries live in the module that owns the data, and they are parameterised.
Connection-type SQL lives only in the connection-types module.
Today, review alone enforces this rule.

A static check scans the repository on every change.
It finds every SQL statement and every database call.
It reports each one as "in home" or "outside home", and it flags SQL text built by string formatting.

**Why this priority**: The rule protects against SQL injection (OWASP A05) and against data access spread into code that does not own the data.
The check is cheap and fast, but it guards an existing rule rather than a new class of defect, so it comes last.

**Independent Test**: Run the check on the current code and confirm that it lists every SQL site with its file, line and status.
Add a scratch file outside every home with one SQL query and one formatted SQL string.
Confirm that the check fails and names both.

**Acceptance Scenarios**:

1. **Given** the repository, **When** the check runs, **Then** it reports every SQL site with file, line and one status: in home, outside home, or formatted.
2. **Given** a new SQL site outside its declared home, **When** a change is proposed, **Then** the check fails and names the file and line.
3. **Given** new SQL text built from a value by string formatting, **When** a change is proposed, **Then** the check fails.
4. **Given** an existing violation in the current code, **When** the check is introduced, **Then** the violation is recorded in a reviewed baseline with a reason, and it is reported as a finding for a separate change, not fixed here.
5. **Given** SQL in a test file, a fixture or the documentation, **When** the check runs, **Then** it is out of scope and not reported.
6. **Given** the reviewed table-owner map, **When** the check runs, **Then** it reports, per table, every module that writes the table without being its owner or an allowed sharer.
   This ownership report informs and never blocks.
7. **Given** a new read of the process environment outside the configuration module, **When** a change is proposed, **Then** the check fails and names the file and line.
8. **Given** a configuration variable read by the configuration module, **When** the check runs, **Then** it reports the variable if it is missing from the configuration reference or from both example environment files.

---

### Edge Cases

- **Slow methods**: Mutation runs, long fuzzing campaigns and deep model checks can take hours.
  They MUST run on a schedule or on demand, never inside the per-change gate time budget.
- **Non-determinism**: Generated-input tests that fail only sometimes are flaky.
  Every per-change run MUST be reproducible from its recorded seed.
- **Coverage noise**: Small, legitimate coverage drops, e.g. from deleted dead code, must not block a change.
  A tolerance and a reviewed baseline update path handle this.
- **Code that does not run in the hermetic group**: Code exercised only by the `local`, `stack` or `root` groups is not visible in CI.
  The agent figure in particular can rise or fall depending on whether the `local` group ran.
  The report MUST label this code as "not measured in CI", not as "uncovered".
- **Scanner false positives**: DAST tools report false positives.
  A reviewed suppression list with reasons stops them from blocking, and it MUST NOT hide new findings of the same class elsewhere.
- **Destructive scan actions**: A dynamic scan can create, delete or lock accounts, sessions and hosts.
  It MUST run only against a disposable instance with seeded data.
- **Vulnerabilities found**: A real vulnerability found by any method is a security issue.
  It is reported privately and fixed in a separate change.
- **Product code bugs found**: Any method can find a real bug.
  Because this feature does not change product code, the bug is recorded and fixed in a separate change, with its regression test.
- **Unreachable targets**: Some logic may sit inside a larger handler with no separate entry point.
  It is tested through the nearest existing interface. If none exists, the target is recorded as a deferred finding.
- **SQL identifiers built from constants**: Some code joins a fixed table or column name into SQL text, e.g. a loop over known table names.
  The constitution allows this, because only values are banned from formatting.
  The SQL check MUST tell such sites apart from formatted values only through a reviewed baseline entry with a reason, never by silent exclusion.
- **SQL text without a database call**: A SQL string can be built in one module and run in another.
  The SQL check MUST report both the text and the call site.
- **Agent constraints**: The host agent MUST stay one standard-library file.
  Test tooling for it lives outside the agent and is never shipped with it.

## Requirements *(mandatory)*

### Functional Requirements

**Scope guard**

- **FR-001**: This feature MUST NOT change product behaviour or product source code in the gateway, frontend, host agent, site or deploy kit.
  It MAY add test files, fixtures, models, scripts, CI configuration, developer dependencies and documentation.
  Every target MUST be tested only through interfaces that already exist, e.g. the HTTP API, the WebSocket endpoints or an existing function.
  If a named target is not reachable that way, it MUST be recorded as a finding and deferred to a separate change, not refactored here.
- **FR-002**: Every new verification method MUST be runnable locally through a documented command, in addition to CI.
- **FR-003**: New developer and CI dependencies MUST be pinned to exact versions and justified beside the pin, per the constitution.
  They MUST NOT enter the shipped image.

**Coverage measurement**

- **FR-004**: The system MUST measure statement and branch coverage of the gateway while the hermetic CI test group runs.
  The gateway figure MUST exclude the host agent.
- **FR-004a**: The system MUST report a separate coverage figure for the host agent.
  It comes from the hermetic group, plus the `local` group when that group runs.
  The report MUST show it, and it MUST NOT be gated.
  Coverage tooling MUST run outside the agent and MUST NOT be embedded in or shipped with it.
- **FR-005**: The system MUST measure statement and branch coverage of the frontend while its unit tests run.
- **FR-006**: CI MUST publish the coverage reports as artifacts of every run, with per-file and overall figures.
- **FR-007**: CI MUST fail a change that lowers overall coverage of the gateway (agent excluded) or frontend by more than 0.5 percentage points below the recorded baseline.
- **FR-008**: The baseline MUST be stored in the repository and changed only by a reviewed change.

**Dynamic security scanning**

- **FR-009**: CI MUST run a dynamic security scan against a disposable instance of the exact image under test.
  The scan covers unauthenticated access, authenticated access and the WebSocket endpoints.
  The authenticated part uses two seeded accounts:
  - one admin account, for reach;
  - one account with the lowest-privilege built-in role, to detect privilege escalation and broken access control.
  Both accounts have seeded TOTP, so the scan passes step-up and reaches step-up-protected routes.
  Seeded credentials exist only on the disposable instance, are never reused elsewhere and never appear in logs.
  The Owner pass creates objects (host, session, share, snippet, token).
  The Viewer pass then requests each object and function by its identifier.
  Every request the Viewer's role does not permit MUST fail as "not found", with no oracle (object- and function-level authorization).
  Requests that carry extra or privileged fields, e.g. `role` or `owner_id`, MUST have those fields refused or ignored.
  Responses to the Viewer MUST NOT contain fields its role may not read (property-level authorization).
  The authenticated passes MUST exclude the login and step-up endpoints, so that the scan does not trip lockout.
  Lockout and rate limits stay covered by the existing hermetic suites.
  The scan runs at two depths:
  - every pull request: a passive scan, at most 5 minutes, report only;
  - every push to `main` and every release tag: a full active scan.
- **FR-010**: The full active scan MUST block the release on any unsuppressed finding of high or critical severity.
  Medium, low and informational findings MUST appear in the report but MUST NOT block.
- **FR-011**: Accepted findings MUST live in a reviewed suppression list, with a reason and a reviewer for each entry.
- **FR-012**: Scan targets MUST be restricted to the disposable CI instance.
  The scan configuration MUST refuse any other target, including targets reached through redirects, spidered links or DNS.
  The instance and the scanner MUST share a network with no route to the internet.
  The scanner's own update and telemetry calls MUST be off.
  On `main` and tags, the scanned image MUST be built from the same commit and Dockerfile as the shipped image, and its digest MUST appear in the report.
- **FR-013**: Scan reports MUST NOT contain secrets. Disclosure of scan details follows FR-043.

**API contract testing (User Story 2)**

- **FR-057**: A contract test MUST generate requests for every operation in the HTTP API contract that is generated offline from the code (no runtime change), and send them to the disposable CI instance as each seeded account.
- **FR-058**: It MUST report as findings: any server error (5xx), any request that breaks the contract's input rules but gets a success response, and any response whose content type differs from the one declared.
  Response bodies MUST also be checked against their declared schema.
  Because no route declares a response schema today, the report MUST count operations with an empty response schema, and the check MUST NOT be presented as response validation for them.
- **FR-059**: On a pull request, the contract test MUST send only safe methods (GET, HEAD) within 3 minutes and report only.
  These 3 minutes come on top of the 5-minute passive scan, so the PR DAST step takes up to 8 minutes plus start-up.
  On `main`, release tags and manual active runs, it MUST cover every method, and a new server error MUST block the release like a high DAST finding (FR-010).
- **FR-060**: Existing findings MUST go in a reviewed baseline with a reason, and be recorded for a separate fix (FR-001, FR-031).
  Missing response schemas MUST be recorded as one deferred target, because declaring them changes product code.
  Contract-test detail follows the DAST disclosure rules (FR-043, FR-046).

**Configuration home (User Story 6)**

- **FR-061**: A static check MUST find every read of the process environment in gateway source, including reads through imported aliases, and report each one outside the configuration module with file and line.
  Environment variables set inside generated scripts or strings, e.g. an install script the gateway sends to a host, are not reads and MUST NOT be reported.
- **FR-062**: Existing reads outside the configuration module MUST go in a reviewed baseline, each with a reason and a deferred target (FR-001).
  The check MUST fail only on reads not in the baseline, and MUST report baseline entries that no longer match as stale.
- **FR-063**: The check MUST report every variable that the configuration module reads but that is missing from `docs/CONFIGURATION.md`, or missing from both `.env.example` and `.env.prod.example`.
  A variable may be exempt only by a reviewed entry with a reason, e.g. "internal tuning knob, not for operators".
  A new undocumented variable MUST fail the check; existing ones go in the reviewed exemption list.
- **FR-064**: The configuration check MUST run with the SQL check, on every change, offline, within the same time budget (FR-053).

**Property-based testing and fuzzing**

- **FR-014**: The system MUST provide property-based tests for these high-risk input handlers, at minimum:
  - path and file-name validation;
  - forward target and host validation;
  - agent protocol frame decoding;
  - MQTT payload validation against the published `v1` contract;
  - CSV host import;
  - command guardrail rule matching;
  - terminal escape-sequence parsing (shell integration markers).
  The targets MUST cover these injection classes: OS command (guardrail bypass), terminal escape, CSV formula, path traversal and SSRF (forward, jump and backup targets).
- **FR-015**: Property-based tests that run on every change MUST be hermetic and deterministic: a fixed seed and a fixed input budget.
  Each test MUST finish within the existing per-suite timeout.
- **FR-016**: Each property-based test file MUST be registered in exactly one runner list: a group of the shared test runner or the dedicated property runner.
  No list may skip it silently.
- **FR-017**: A scheduled fuzzing campaign MUST run on the same handlers and keep its corpus between runs.
  For each crash, hang or unhandled exception, it MUST open a private security advisory draft with the reproducing input, and a public signal as in FR-045.
  The only allowed outcomes for a handler are: accept the input, or refuse it with the handler's documented error type or refusal value.
  Any other exception, a hang past the deadline or a process exit counts as a crash (A10).
  The public signal MUST be generic only, e.g. "crash found, triage pending", with no input, stack trace or handler detail.
- **FR-018**: Each minimal failing input found MUST be added as a permanent regression case.

**Mutation testing**

- **FR-019**: The system MUST run mutation testing, on a schedule and on demand, on these modules at minimum:
  - the permission layer;
  - step-up authentication;
  - agent update signature verification;
  - share scope checks.
- **FR-020**: Each mutation run MUST publish a score per module and a list of surviving mutants with file and line.
  A score below baseline MUST open or update one public issue per module with the score and the survivors.
  The public issue lists file, line and operator only, with no diff.
  A survivor that a maintainer judges to show an exploitable gap MUST move to a private advisory and leave the public issue.
  Why public by default: a survivor shows where a test is weak, not how to break the code.
  File, line and operator alone give no exploit, and public issues invite outside contributors to strengthen the tests.
- **FR-021**: Mutation runs MUST work only in a temporary copy and MUST NOT modify the tracked source tree.
- **FR-022**: Equivalent mutants MUST be recorded with a reason, so that later runs do not report them again.

**Formal methods**

- **FR-023**: The system MUST provide formal models, with stated safety properties, for these protocols:
  - session attach/detach lifecycle;
  - step-up grant and expiry;
  - instance fencing (one gateway per data volume);
  - agent reconnect and supersede;
  - share revocation.
- **FR-024**: Each model MUST name the design document and the `INV-NN` invariants it checks, and it MUST state its bounds and simplifications.
  Each bound MUST carry a one-line justification of why it suffices for the property, e.g. "2 gateways are enough to show a fencing race".
- **FR-025**: CI MUST re-check every model when the model changes, and a failed property MUST block the change.
- **FR-026**: For each model, a deliberately broken variant MUST exist that the checker rejects.
  This proves that the properties are not trivially true.

**Gates, documentation and governance**

- **FR-027**: The scheduled methods MUST follow this gate policy:
  - A new fuzzing crash, hang or unhandled exception MUST block the next release until a maintainer triages it.
  - A mutation score below its baseline MUST notify maintainers and MUST NOT block a release.
- **FR-028**: The per-change CI time MUST NOT grow by more than 10 minutes because of this feature.
  Per-change CI time is the wall time from the push to the end of the last required check on a PR.
  Growth is the median over 3 PRs after delivery minus the median over the last 3 PRs before it.
  The new checks run in parallel with the existing ones, so growth stays near zero while the slowest new check ends before the existing pipeline does. If the existing workflows are disabled, the reference is the fixed time measured before delivery (about 32 minutes on 2026-12-14).
- **FR-029**: The developer documentation MUST explain each method: what it answers, how to run it, how to read its report, and how to handle a finding.
- **FR-030**: Doc counts that CI checks (suites, checks) MUST stay correct after new suites are added.
- **FR-031**: Findings from any method that reveal real product bugs MUST be recorded for a separate fix, not fixed inside this feature.
  A security finding follows the `SECURITY.md` timelines: acknowledgement within 7 days, assessment within 30 days.
  A `qa:fuzz-triage` issue MUST be triaged within 7 days.
  Once a finding is assessed, the fix-time targets are: critical 7 days, high 30 days, medium 90 days.
  Low and informational findings are fixed when convenient, or suppressed with a reason.
  The fix ships in a separate change, with its regression test.

**Pipeline security and disclosure** (OWASP Top 10 CI/CD Security Risks)

- **FR-032**: Required checks: `qa / cov-py`, `qa / cov-web`, `qa / prop` and `qa / formal` MUST be required for merging to `main`, through a repository ruleset.
  The ruleset MUST also require code-owner review, so that FR-033 is enforced.
  Only organization owners may change the ruleset (CICD-SEC-1).
- **FR-033**: Changes to `scripts/quality/`, `tests/fixtures/quality/`, `tests/prop/`, `tests/formal/`, `Taskfile.yml` and `.github/workflows/qa*.yml` MUST need maintainer review through CODEOWNERS (CICD-SEC-1).
- **FR-034**: Every gate MUST read its baseline, suppressions and equivalents from the base branch, not from the PR head.
  A change to those files takes effect only after it merges (CICD-SEC-1).
- **FR-035**: Workflows MUST trigger on `pull_request`, `push`, `schedule` and `workflow_dispatch` only.
  `pull_request_target`, and `workflow_run` on PR code, MUST NOT be used.
  A job that runs PR code MUST hold no secrets and only `contents: read` (CICD-SEC-4).
- **FR-036**: Each job MUST declare its own token permissions, and only the ones the plan lists for it (CICD-SEC-5).
  Manual runs MUST be accepted only from the `main` ref, and need write access to the repository (CICD-SEC-2).
  The manual inputs `depth` and `gate` only choose what runs. They MUST NOT change a threshold, a baseline or a suppression.
- **FR-037**: `QA_ADVISORY_TOKEN` MUST be a fine-grained token for this repository only, with only *Repository security advisories: write*.
  It expires after at most 90 days, and a named maintainer rotates it (CICD-SEC-6).
- **FR-038**: `QA_CORPUS_KEY` MUST be 32 random bytes.
  The corpus and the DAST reports MUST use separate derived keys, with a random 96-bit nonce per seal and a key id in each sealed file.
  Rotation is yearly, or at once on suspected leak.
  After rotation, older sealed data is discarded, not re-sealed (CICD-SEC-6, A04).
- **FR-039**: If a required secret is missing in a run that needs it, the job MUST fail with exit 2.
  It MUST NOT fall back to plaintext output.
- **FR-040**: Every external tool, image, jar, binary, action and package MUST be pinned by digest, hash or commit SHA, and verified before use.
  This includes the Vitest coverage plugin, whose integrity hash is pinned (CICD-SEC-3, CICD-SEC-9, A03).
  The QA dependencies MUST get a weekly vulnerability scan.
- **FR-041**: Code, reports and findings MUST NOT be sent to any service outside GitHub (CICD-SEC-8).
- **FR-042**: Retention: plain artifacts 14 days; sealed artifacts 30 days; fuzz corpus caches are replaced each run (CICD-SEC-7).
- **FR-043**: Job logs MUST print only progress, counts and the result line.
  DAST and fuzz tool output MUST go to sealed files.
  The summary MUST render only fields allowed by the result schema, and metric values MUST be numbers (CICD-SEC-10).
- **FR-044**: Changes to suppressions, equivalents and baselines are audited through PR history.
  Closing a `qa:fuzz-triage` issue MUST include a reason and a link to the private advisory (A09).
- **FR-045**: The public fuzz signal MUST NOT name the handler.
  Its title is `fuzz: crash found, triage pending (#<opaque id>)`.
- **FR-046**: On a fork PR, the passive DAST scan MUST publish counts only, and no artifact.
- **FR-047**: Mutation and fuzz runs MUST use a fresh temporary data directory and no production data.
  Only the reporting step MUST hold secrets.
  The mutation worktree MUST be removed when the run ends, even on failure.
**SQL placement (User Story 6)**

- **FR-049**: A static SQL check MUST scan all product source (gateway, agent, frontend, scripts, deploy kit).
  It MUST find every database call and every SQL statement text, and report each with file, line and status: in home, outside home, or formatted.
  Tests, fixtures and documentation are out of scope.
  Test-harness scripts that live in `scripts/`, e.g. end-to-end, smoke, load and fixture scripts, count as tests.
  Each such exclusion MUST be listed by path pattern, with a reason, in the reviewed SQL home file.
  Operator scripts that ship in the deploy kit, e.g. the backup script, stay in scope.
- **FR-050**: SQL homes MUST be declared in one reviewed file that follows the constitution's home table:
  schema and migrations in the database module, queries in gateway modules, and connection-type SQL (SQL on the `connection_type` column) only in the connection-types module.
  The host agent, the frontend, scripts and the deploy kit have no SQL home.
  Which gateway module owns which table is out of scope: several modules legitimately share tables, e.g. `hosts`, so the check enforces the module level only.
- **FR-051**: The check MUST flag SQL text built from values by string formatting (f-strings, `%`, `.format`, concatenation).
- **FR-052**: Existing violations MUST go in a reviewed baseline, each with a reason, e.g. "identifier from a fixed tuple".
  The check MUST fail only on sites not in the baseline.
  Every baseline entry that names a real defect MUST also be recorded as a deferred finding (FR-001).
- **FR-053**: The check MUST run on every change, within the per-change time budget, and block the change on a new violation.
  It MUST run offline with local rules only, and it MUST send no code or metrics to any outside service (FR-041).

**Data ownership (User Story 6, report only)**

- **FR-054**: A reviewed table-owner map MUST name, for every table in the database schema, one owner module, the modules allowed to share it, and a reason for each sharer.
  The database module may write any table for migrations, and the erasure module may delete from any table, each by an explicit sharer entry.
- **FR-055**: The check MUST parse each SQL statement it finds, list the tables it reads and the tables it writes, and report per table:
  writes by modules that are neither owner nor allowed sharer, tables missing from the map, and statements it could not parse.
- **FR-056**: The ownership report MUST NOT block a change, because most tables are shared today.
  It MUST appear in the summary as counts, and its detail MUST go to the check's plain artifact.
  Making it blocking is a separate, later decision, recorded as a deferred target.

- **FR-048**: `docs/QUALITY.md` MUST map each category of the OWASP Top 10:2025 and the OWASP API Security Top 10:2023 to the method that covers it, or state why it is out of scope.

### Key Entities

- **Coverage baseline**: The accepted overall and per-area coverage figures that the gate compares against. It changes only by review.
- **Coverage report**: Per-file and overall statement and branch coverage for one run, kept as a CI artifact.
- **DAST finding**: One issue from the dynamic scan: class, severity, location and evidence. It is open, suppressed (with reason) or fixed.
- **Suppression list**: Reviewed record of accepted findings, each with a reason and a reviewer.
- **Property**: A rule that must hold for every input of one handler, with its seed and input budget.
- **Fuzzing corpus**: The set of saved inputs that drives a fuzzing campaign and grows between runs.
- **Regression case**: A minimal failing input, kept forever as a fixed test case.
- **Mutant**: One deliberate small fault. It is killed (a test failed), survived, or recorded as equivalent.
- **Mutation score**: The share of non-equivalent mutants killed, per module.
- **Formal model**: An abstract description of one protocol, with its bounds, simplifications and linked invariants.
- **Safety property**: A statement that the model checker proves for every reachable state within bounds.
- **Counterexample**: A step-by-step trace that breaks a property.
- **SQL home map**: The reviewed list of places where SQL may live, with the rule for each.
- **SQL site**: One database call or SQL statement text, with file, line and status (in home, outside home, formatted).
- **SQL baseline**: Reviewed record of accepted existing SQL sites that break the rule, each with a reason.
- **Table-owner map**: Reviewed record of each table's owner module and allowed sharers, with reasons.
- **Ownership finding**: One write to a table by a module that is neither its owner nor an allowed sharer, or one table missing from the map.
- **Config home file**: Reviewed record of the module allowed to read the environment, and of variables exempt from documentation, each with a reason.
- **Config baseline**: Reviewed record of existing environment reads outside the configuration module, each with a reason.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every merged change after delivery has a gateway and a frontend coverage report.
  No change lowers overall coverage by more than 0.5 percentage points without a reviewed baseline update.
- **SC-002**: Maintainers can name the 10 least-covered security-relevant modules within 5 minutes of opening a report.
- **SC-003**: Every release candidate passes a dynamic scan that covers at least 90% of the HTTP routes the code declares and 100% of the WebSocket endpoints, with zero open blocking findings.
  The lowest-privilege pass gets zero 2xx responses from routes its role does not permit.
  Routes found by spidering but not declared in the code are listed as "unknown inventory", as a warning.
- **SC-004**: At least the 7 input handlers listed in FR-014 have property-based tests.
  Each runs at least 500 generated inputs per CI run, within the existing per-suite timeout.
- **SC-005**: The scheduled fuzzing campaign runs at least weekly, with at least 30 minutes per handler.
- **SC-006**: Within the first two scheduled runs after delivery, every surviving mutant in each target module is triaged: killed by a new property suite, recorded as equivalent, or deferred to a separate change.
  Each module's score, counting only killed and non-deferred survivors, reaches at least 80%.
  Deferred survivors are listed, and the 80% target on the raw score applies once their deferred tests land.
- **SC-007**: All 5 protocols listed in FR-023 have formal models that pass the checker, and each has a broken variant that the checker rejects.
- **SC-008**: Per-change CI time grows by no more than 10 minutes, measured as in FR-028.
- **SC-009**: Zero lines of product source code change in this feature.
  A diff of the gateway, frontend, agent, site and deploy-kit source shows no changes.
- **SC-010**: A new contributor can run each of the six methods locally by following the documentation, without further help.
- **SC-011**: The SQL check reports 100% of database call sites in product source, and it finishes in under 2 minutes per change.
  A planted SQL site outside every home and a planted formatted SQL string each make it fail.
  After delivery, the number of unbaselined SQL violations on `main` stays at zero.
- **SC-012**: The ownership report covers 100% of the tables in the database schema, parses at least 95% of the SQL texts it finds, and lists every write outside the owner map.
  It adds no blocking check.
- **SC-013**: The contract test exercises 100% of the operations in the generated HTTP contract on each active run, with zero unbaselined server errors on `main`.
  A planted server error in a scratch build makes it fail.
- **SC-014**: The configuration check reports 100% of environment reads in gateway source and 100% of undocumented configuration variables, in under 30 seconds.
  A planted environment read outside the configuration module and a planted undocumented variable each make it fail.

## Assumptions

- "We don't change the existing code" means the product source.
  Test files, fixtures, scripts, CI workflows, developer dependencies and documentation are added or changed as needed.
- Product bugs and vulnerabilities found by the new methods are fixed in separate, later changes.
- The existing hermetic test runner and its groups stay the single source of truth for which tests run.
- Coverage is measured on the hermetic CI group.
  The `local`, `stack` and `root` groups are not included in the CI baseline.
- The host agent is a separate, signed product.
  Its coverage is reported apart from the gateway and is not gated (FR-004a).
- The initial coverage baseline is the coverage measured on the main branch when the gate is introduced, not an absolute target.
- The dynamic scan runs only in CI, against the image built in the same pipeline, with seeded test data.
- Mutation testing and long fuzzing campaigns run on a schedule (at least weekly) and on demand.
- Formal models check bounded state spaces. They complement tests and do not replace them.
- All new tooling is free or open source, and it runs on the existing CI provider without paid services.
- The SQL check verifies placement and formatting only.
  Taint-based SQL injection analysis stays with the existing CodeQL scan.
