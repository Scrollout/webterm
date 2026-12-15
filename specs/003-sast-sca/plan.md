# Implementation Plan: SAST and SCA testing methods

**Branch**: `003-sast-sca` | **Date**: 2026-12-15 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/003-sast-sca/spec.md`

## Summary

Add two QA methods that work like DAST (spec 001) and feed the report (spec 002).

- **`qa:sast`**: Bandit on the Python code, about 10 project Semgrep rules on the frontend and project patterns. Gate on new findings against a base-branch baseline. Full HTML with lines locally; counts per rule and file only in CI.
- **`qa:sca`**: pip-audit on `gateway/requirements.lock`, `npm audit --omit=dev` on the frontend, Trivy on the product image that the `sca` job builds (main, tags, weekly). Gate on critical/high with a fix. Plain HTML report in the `security-scan` artifact.

Both write a result (`sast`, `sca`), get a section in the QA report and rows in the findings report, and join the release gate.

## Technical Context

**Language/Version**: Python 3.12 (QA scripts), POSIX sh (task wrappers), GitHub Actions YAML
**Primary Dependencies**: Bandit 1.9.4 (new), pip-audit 2.10.1 (moved to hashed pins), Semgrep and Trivy (already pinned), npm (runner)
**Storage**: files under `.qa/sast/`, `.qa/sca/`; fixtures in `tests/fixtures/quality/`
**Testing**: `--self-test` in each gate script with planted findings (SC-001, SC-002); a CI leak check for SAST (SC-008); report self-test from spec 002
**Target Platform**: developer machines (WSL/Linux, macOS) and `ubuntu-latest` runners
**Project Type**: QA tooling inside the existing web application repository
**Performance Goals**: SAST ≤ 5 min (measured 5 s for Bandit), lock-file SCA ≤ 3 min (SC-003)
**Constraints**: no product code change (FR-019, SC-007); no secret in PR jobs (FR-020); SAST lines never in CI output (FR-016)
**Scale/Scope**: 80 k Python lines, frontend `src/`; 238 Bandit findings today (201 warn or excluded, 37 fail-level); 0 product advisories today

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.* Constitution 3.0.0.

| Principle | Status | Notes |
|---|---|---|
| I. Security First | ✅ Pass | The checks find security bugs; nothing in the product changes. PR jobs get no secret. SAST lines stay local by choice (Clarifications Q1). The private-reporting rule was removed in 3.0.0, so plain SCA reports are allowed. |
| II. Invariants | ✅ N/A | No invariant code changes. |
| III. Every change tested; releases gated | ✅ Pass | Each gate has a self-test with planted findings; the release gate gains `sast` and `sca` (FR-018). This also closes IV's gap: "no CI job enforces" shipped-dependency audits. |
| IV. Few, pinned, verified dependencies | ✅ Pass | One new tool (Bandit) with `# why:` and hashes; its dependencies are already pinned. pip-audit moves from a version pin to hashes. Trivy and Semgrep reuse existing pins. |
| V. Agent separate and signed | ✅ Pass | The agent is read, never changed; its signature is untouched. |
| VI. Compatibility | ✅ Pass | Result schema gains two methods (`sast`, `sca`): additive. Report schema gains two sections: additive. |
| VII. Design system, accessible | ✅ Pass | HTML reports are QA output, not product UI; semantic tables, text labels, no colour-only meaning. |
| VIII. Explain the why | ✅ Pass | `docs/QUALITY.md` gains SAST and SCA under "The methods"; each rule has a `message` with the fix. |
| Home for everything | ✅ Pass | `scripts/quality/`, `scripts/quality/semgrep/`, `tests/fixtures/quality/`, `.github/workflows/qa*.yml`, `Taskfile.yml`. |

**Post-design re-check (after Phase 1)**: unchanged, all pass.

## Project Structure

### Documentation (this feature)

```text
specs/003-sast-sca/
├── plan.md              # this file
├── research.md          # R1–R8: tools, mapping, keys, measurements
├── data-model.md        # findings, baseline, suppressions, results, detail files
├── quickstart.md        # validation runs
├── contracts/
│   ├── sast-report.schema.json   # .qa/sast/report.json (CI-safe: no lines)
│   └── sca-report.schema.json    # .qa/sca/report.json
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
scripts/quality/
├── sast.sh                 # new: runs Bandit + Semgrep security rules, then sastgate.py
├── sastgate.py             # new: normalise, key, baseline, gate, result `sast`, report.json, local HTML
├── sast_html.py            # new: full local HTML (lines, snippets); refuses to run in CI
├── semgrep/security.yml    # new: ~12 project rules
├── sca.sh                  # new: pip-audit, npm audit, optional Trivy image scan, then scagate.py
├── scagate.py              # new: merge, OSV severity, suppressions, gate, result `sca`, report.json + HTML
├── result.py               # METHODS += sast, sca
├── sum.py                  # LABELS += sast, sca
├── report.py               # sections sec_sast, sec_sca; findings rows from both (spec 002 FR-021)
├── report_check.py         # leak modes for the new detail files
├── requirements.txt        # + bandit, + pip-audit (hashes, # why:)
└── README.md               # new methods
tests/fixtures/quality/
├── sast-baseline.json      # first baseline: every finding at gate-on (FR-006a)
├── sast-config.json        # excluded Bandit tests and paths, with reasons
├── sca-suppressions.json   # [] at start
└── sast-plants/            # planted positives and negatives per rule and class (SC-001)
.github/workflows/
├── qa.yml                  # jobs sast, sca (lock files; artifact sca-report) on PR and main; sca job builds and scans the image on main/tags; report and sum jobs need both; gate needs dast, sast, sca
└── qa-weekly.yml           # sca job with image scan; pip-audit from hashed pins
Taskfile.yml                # qa:sast, qa:sca; both in `qa`
docs/QUALITY.md             # two method entries
```

**Structure Decision**: same layout as the DAST and SQL methods of spec 001: a shell wrapper, a gate script with `--self-test`, fixtures on the base branch, one result per method.

## Delivery order

1. Pins and `result.py`/`sum.py` method names (foundation).
2. US1 SAST: rules, gate, plants, first baseline, CI job, leak check.
3. US2 SCA: lock-file scans, gate, suppressions, CI job; then the image scan step.
4. US3 report: sections and findings rows; docs.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Two output modes for SAST (local HTML vs CI counts) | Clarifications Q1: line detail must not reach public CI artifacts | One plain mode would publish exploitable lines for unfixed code |
| OSV lookup for pip-audit severity | pip-audit reports no severity; FR-011 needs critical/high | Treating every pip advisory as high would fail on low-risk advisories |
