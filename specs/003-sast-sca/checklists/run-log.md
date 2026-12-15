# Run log: SAST and SCA (spec 003, T026)

Local runs on 2026-12-15, branch `003-sast-sca`, WSL2 (Linux 6.18), Python 3.12 QA venv, Node 24, Docker.

## Quickstart §1 – SAST locally (SC-001, SC-003)

- `task qa:sast`: **pass** · 0 new · 150 known · 13–21 s (limit 5 min).
- `.qa/sast/sast-report.html` and `.qa/sast/report.json` written.
- `sastgate.py --self-test`: **ok**. 23 planted findings found at the right file and line; 9 negatives give none of their rules; the excluded test file gives nothing. All 7 FR-003 classes found.
- A broken negative plant (`sha256` → `md5`) made the self-test fail, as it must.
- Product findings on `main` (first baseline, FR-006a): 7 high, 34 medium, 109 low in 34 files and 17 rules. All entries: reason "pre-existing, not yet triaged", review by 2027-03-15.

## Quickstart §2 – SAST gate behaviour (SC-006)

On a temp copy of the product tree (`QA_SAST_ROOT`):

1. New `subprocess.run(..., shell=True)` in a gateway module → **fail**, `NEW high B602` listed first.
2. Baseline from the PR copy only: covered by the self-test (the gate reads the baseline through `basefile.py`).
3. A baselined line removed → **warn**, `stale baseline entry B324 in agent/ptyd.py`.

## Quickstart §3 – SAST in CI stays line-free (FR-016, SC-008)

- `sast_check.py`: **leaks=0** over 3 outputs (console, result, `report.json`).
- Same check with CI mode off finds 6 leaks (line and code in `findings.json` and the HTML), so the check can fail.

## Quickstart §4 – SCA locally (SC-002, SC-003)

- `task qa:sca`: **pass** · pip 0 advisories · npm 0 advisories · 2–4 s (limit 3 min).
- `QA_SCA_IMAGE=1 task qa:sca`: **warn** · 196 open image advisories (47 high, 61 medium, 68 low, 20 unknown), none with a fix. 23 s with a cached image build.
- Cold image build and scan: 98 s build + 12 s save and Trivy = 110 s. Under 10 minutes, so the `sca` job timeout stays at 15 minutes.
- `scagate.py --self-test`: **ok**, 8 cases (high with fix fails; medium warns; critical without fix warns; active suppression passes; expired suppression fails; expired entry alone warns; missing scan warns; OSV offline with a fix fails).
- Live OSV check on `jinja2==2.10`: 1 high with a fix **blocks**, 5 medium open. pip-audit listed each advisory twice; the gate now removes duplicates.

## Quickstart §5 – Report (SC-005)

- `task qa:report`: SAST and SCA sections present; `findings.html` lists `C-nn` (64 rule/file groups) and `S-nn` (97 advisories) after the reviewed rows. High and medium as blocks, 130 low rows in one table.
- `report.py --self-test`: **ok**. `report_check.py`: 90 builds, **leaks=0** (a path planted inside an advisory title was first found to pass; each part is now checked as a cell).

## Quickstart §6 – Scope (SC-007)

- `git diff --name-only main -- gateway frontend agent deploy Dockerfile`: **empty**.

## Lint (T027)

- ruff F/E9 on changed Python: pass. shellcheck `sast.sh`, `sca.sh`: pass. actionlint `qa.yml`, `qa-weekly.yml`: pass.

## Build tools (T029–T030, FR-009a)

- `task qa:sca` with the full npm audit: **warn** · shipped packages 0 · build tools 22 open, 7 critical or high (cross-spawn, vite, js-yaml …). Matches the 25 Dependabot alerts on the frontend dev scope (Dependabot counts vite twice, once per installed version).
- `scagate.py --self-test`: **ok**, 9 cases. A critical build-tool advisory with a fix warns. With the gate changed to block on it, the case fails, as it must.
- `report.py --self-test`: **ok**. `report_check.py`: **leaks=0**.


## Upstream image and summary (T031–T032, FR-009b, FR-021a)

- Upstream image `ghcr.io/sm26449/webterm:latest` (digest `sha256:f732fe76…93fc`) scanned by the pinned Trivy in 29 s: 196 advisories (47 high), none with a fix. Same figures as a local build of this checkout.
- `task qa:sca` without `QA_SCA_IMAGE`: **warn**, scan state `image upstream`, never blocks.
- `scagate.py --self-test`: **ok**, 11 cases. A high image advisory with a fix fails for a built image and warns for the upstream image; with the exception removed, the upstream case fails.
- SCA headline: optional parts are dropped whole, not cut ("image not sca" before).
- `glance.py` on local results: checks, coverage (backend, frontend, agent), test strength and open problems by source. `sum_check.py`: **leaks=0**; a version that printed a finding cell gave leaks=6.
