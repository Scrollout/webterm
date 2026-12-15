# Quickstart: validate SAST and SCA

Prerequisites: the QA virtualenv (`python3 -m pip install --require-hashes -r scripts/quality/requirements.txt`), Node for `npm`, Docker for the image scan.

## 1. SAST locally (US1, SC-001, SC-003)

```bash
task qa:sast
```

Expected: ends in under 5 minutes with pass or warn. Writes `.qa/sast/sast-report.html` (lines and snippets) and `.qa/sast/report.json` (counts only).

```bash
python3 scripts/quality/sastgate.py --self-test
```

Expected: every class in FR-003 is found in `tests/fixtures/quality/sast-plants/` with the right file and line; negatives give no finding.

## 2. SAST gate behaviour (US1 scenarios 2–4, SC-006)

In a scratch branch:

1. Add `subprocess.run(cmd, shell=True)` with `cmd` from a request to a gateway module. Run `task qa:sast` → fail, the new finding listed first.
2. Add a baseline entry for it in the same branch, with `GITHUB_BASE_REF=main`. Run again → still fail (the base branch has no entry).
3. Delete a baselined finding's code. Run again → warn, the stale entry named.

## 3. SAST in CI stays line-free (FR-016, SC-008)

```bash
python3 scripts/quality/sast_check.py
```

Expected: exit 0. It plants a finding with a known line and snippet, runs `sast.sh` with `GITHUB_ACTIONS=true`, and searches every output file and the console for that line number and snippet (T013). No HTML file is written.

## 4. SCA locally (US2, SC-002, SC-003)

```bash
task qa:sca
QA_SCA_IMAGE=1 task qa:sca
```

Expected: the first ends in under 3 minutes and lists lock-file advisories; the second also scans the locally built image. Writes `.qa/sca/sca-report.html`.

```bash
python3 scripts/quality/scagate.py --self-test
```

Expected: a planted high pip advisory with a fix fails; a planted medium npm advisory warns; an active suppression passes; an expired one fails; "not measured" warns.

## 5. Report (US3, SC-005)

```bash
task qa:report
```

Expected: `findings.html` lists open SCA findings (`S-nn`) and SAST rule/file groups (`C-nn`) under "Findings to fix", and the QA report has "Source code security (SAST)" and "Dependency vulnerabilities, product (SCA)" sections.

## 6. Scope (SC-007)

```bash
git diff --name-only main... -- gateway frontend agent deploy Dockerfile
```

Expected: empty.
