# Data model: SAST and SCA

## SAST finding (internal, `.qa/sast/findings.json`, local only in full)

| Field | Type | Rule |
|---|---|---|
| tool | `bandit` \| `semgrep` | |
| rule | string | Bandit test id (e.g. `B602`) or Semgrep rule id |
| class | enum | `injection`, `path`, `deserialisation`, `crypto`, `secret`, `subprocess`, `xss`, `other` |
| severity | `high` \| `medium` \| `low` | research R2 mapping |
| file | repo-relative path | under `gateway/app`, `agent/`, `frontend/src` only (FR-002) |
| line | int | local outputs only; never in CI files (FR-016) |
| snippet | string | local outputs only |
| explanation | string | rule message |
| fix | string | from `sast-config.json` per rule |
| key | string | `tool:rule:file:sha12:occurrence` (research R4) |

## SAST baseline entry (`tests/fixtures/quality/sast-baseline.json`, base branch)

| Field | Type | Rule |
|---|---|---|
| key | string | as above; unique |
| rule, file | string | copy for reading |
| reason | string | ≥ 20 characters; first baseline: `pre-existing, not yet triaged` |
| reviewer | string | GitHub login |
| added, review_by | `YYYY-MM-DD` | first baseline: review_by = added + 90 days (FR-006a) |

States: active → stale (no finding matches: warn, FR-007) → removed. Active → overdue (review_by passed: warn).

## SAST config (`tests/fixtures/quality/sast-config.json`)

`{"exclude_tests": [{"id": "B110", "reason": "…"}], "exclude_paths": [{"glob": "…", "reason": "…"}], "fix": {"B602": "…"}, "class": {"B602": "injection"}}`

## SCA finding (`.qa/sca/report.json`, plain)

| Field | Type | Rule |
|---|---|---|
| ecosystem | `pip` \| `npm` \| `npm-dev` \| `image` | `npm-dev`: build tool, only in the frontend lock file's dev scope (FR-009a); never fails |
| package, version | string | |
| id | string | advisory id; `aliases[]` |
| severity | `critical` \| `high` \| `medium` \| `low` \| `unknown` | research R5 |
| fixed_in | string \| null | null = no fix |
| title | string | advisory summary |
| suppressed | bool | an active entry of `sca-suppressions.json` matched |

## SCA suppression (`tests/fixtures/quality/sca-suppressions.json`, base branch)

Same fields and checks as `deps-suppressions.json` (spec 002 FR-020), with ecosystem `pip`, `npm`, `npm-dev` or `image`. Advisory ids: CVE, GHSA, PYSEC, plus the distribution ids `DSA-`, `DLA-`, `USN-`, `ALAS-` and `RHSA-` (image findings).

## Results (`result.py`)

| Method | Status rule | Metrics |
|---|---|---|
| `sast` | fail: new high/medium; warn: new low, stale or overdue entries; pass otherwise | `new_high`, `new_medium`, `new_low`, `baselined`, `stale`, `overdue`, `files`, `rules` |
| `sca` | fail: shipped critical/high with fix, not suppressed; warn: others, build tools or not measured | `critical`, `high`, `medium`, `low`, `unknown` (shipped only), `build_tools`, `build_tools_high`, `suppressed`, `expired`, `not_measured`, `image_scanned`, `image_upstream`, `image_open` |

## Detail files read by `report.py`

| Method | File | Content |
|---|---|---|
| `sast` | `.qa/sast/report.json` | contracts/sast-report.schema.json: counts per rule and file; no line or snippet |
| `sca` | `.qa/sca/report.json` | contracts/sca-report.schema.json: every finding |

## Findings report rows (spec 002 FR-021)

- SCA: one row per open finding: ID `S-nn`, priority from severity, where = `package version (ecosystem)`, fix = "upgrade to fixed_in".
- SAST: one row per (rule, file) with new or baselined findings: ID `C-nn`, priority from the highest severity, where = file, problem = rule explanation + count, fix = rule fix + "Run `task qa:sast` to see the lines".
