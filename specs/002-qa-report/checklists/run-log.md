# Run log: QA report

Local and CI runs for spec 002. Figures only; no finding detail.

## T019 — quickstart §1–§3, local (2026-12-15, WSL2, Python 3.12)

| Step | Result |
|---|---|
| §1 `task qa:sql`, `task qa:config` | exit 0, 22 s together |
| §1 `task qa:formal` | not run: no Java on this machine (`formal.sh` exits 2). CI runs it. |
| §1 `task qa:report` | exit 0 in 1.1 s (build and leak check). 3 methods, 3 sections, 77 rows, withheld 0. |
| §1 output sizes | `report.json` 9.7 KB · `report.md` 4.9 KB · `report.html` 9.0 KB · `comment.md` 5.0 KB |
| §1 offline HTML | no `<script>`, `<link>`, `<img>` or URL in `report.html` |
| §1 full local results (11 methods) | built in 0.06 s; 172 rows; cross-check 60 figures, 0 differ |
| §2 `report.py --self-test` | exit 0: sections, cuts, HTML rules, comment marker, comparison with a main report, cross-check 67 figures |
| §2 `report_check.py` | exit 0: 10 plants × 4 modes, 80 builds, 20 refused as CI would, 0 leaks |
| §2 negative check | allowlist and secret patterns disabled in a scratch run: 160 leaks, exit 1 |
| §3 missing `owners.json` | exit 0; section reads "Detail not available: detail file sql/owners.json not found" |
| §3 non-number metric | exit 0; overview row "⏭️ skip · invalid result"; the planted text is in no output |

## US3, US2 and local polish (2026-12-15, local)

| Check | Result |
|---|---|
| T030 scope guard (spec 001 quickstart §0, `origin/main...HEAD`) | empty output |
| T030 lint | ruff F on new and changed Python: clean · shellcheck `report.sh`, `report_fetch.sh`: clean · actionlint `qa.yml`, `qa-weekly.yml`: clean |
| Pre-existing, not in scope | ruff F401 in `dastgate.py` and `dast_authz.py` (from `main`, #9); actionlint notes in `docker-publish.yml` |
| Debt section, real fixtures | 21 deferred targets, 8 files, 340 entries; ages 0 days (all entries reached `main` on 2026-12-15); build 0.2 s with history |
| Debt self-test (T025) | throwaway repo, commits on 2026-01-01 and 2026-03-01: ages 69 and 10, one overdue entry: ok |
| Weekly sections, real local results | mutation: 4 modules, 42 survivors (30 shown for one file); fuzz: "open triage issues not fetched" locally (CI fetches them) |
| Leak check | 10 plants × 5 modes (adds fixture text), 90 builds, 0 leaks. It found one gap first: `weekly.date` and `run.started` had no pattern; fixed in the schema. |
| Self-test | sections, cuts, weekly block (stale, sections never copied), comparison, debt ages, cross-check: ok |

## T032 — dependency scan triage and reviewed suppressions (2026-12-15)

Weekly run 49568845880 on `main`: "Dependency vulnerabilities" failed at pip-audit (npm audit and Trivy did not run).

| Package | Advisories | Fixed in | Why not upgraded |
|---|---|---|---|
| `mcp` 1.29.0 | 5 (1 high, 4 moderate): OAuth, HTTP transport and server auth | 1.30.0 | Semgrep 1.189.0 (latest) pins `mcp` to exactly 1.29.0 |
| `wcmatch` 8.5.2 | 1 moderate: ReDoS on multi-star patterns | 11.2 | Semgrep 1.189.0 requires `wcmatch` 8.x |

- Exposure: an import trace of a real offline `semgrep scan` loads `mcp` modules but runs no MCP client, server, transport or OAuth flow; it does not load `wcmatch`. QA pins never enter the image.
- Decision (maintainer, 2026-12-15): reviewed suppression, review by 2027-03-15 (`deps-suppressions.json`, FR-020).
- Local check with pip-audit 2.10.1: "No known vulnerabilities found, 6 ignored", exit 0. With one entry removed: exit 1. An entry past its review date is not applied; malformed entries exit 2.
