# Data Model: Testing Methods Upgrade

All persistent data is JSON in `tests/fixtures/quality/`, changed only by reviewed PRs.
Run output is JSON results ([contracts/qa-result.schema.json](contracts/qa-result.schema.json)) kept as CI artifacts.

## Coverage baseline: `coverage-baseline.json`

| Field | Type | Rule |
|-------|------|------|
| `gateway.line`, `gateway.branch` | number 0–100, 2 decimals | Gated. The agent is excluded (FR-004). |
| `frontend.line`, `frontend.branch` | number 0–100 | Gated (FR-005). |
| `agent.line`, `agent.branch` | number 0–100 | Reported only, never gated (FR-004a). |
| `tolerance` | number | Fixed at `0.5` points (FR-007). |
| `commit` | string (SHA) | The commit on `main` the baseline was measured on. |
| `files` | object: path → line % | Per-file line figures from the same run. Not gated: `covgate.py` uses them only to list the files that lost coverage (quickstart §1). |

**Validation**:
- If `current < baseline - tolerance` for any gated figure, `cov-*` fails.
- Raising a figure is allowed only in a PR that changes this file.

## Coverage report (artifact)

`coverage.json` from coverage.py, and `coverage-summary.json` from Vitest, as produced by the tools.
`covgate.py` derives the following from them:

- the top 10 files by coverage drop;
- the 10 least-covered security-relevant modules (SC-002). These are modules named in `authz.py` route permissions, or matched by the `INV-NN` anchor list.
- the "not measured in CI" label for files reached only by the `local`, `stack` or `root` groups. The list is read from the group names in `run-tests.sh`, which is not modified.

## DAST suppression: `dast-suppressions.json` (array)

| Field | Type | Rule |
|-------|------|------|
| `rule` | string (ZAP plugin id) | Required. Matches this rule only. |
| `url` | string (regex, anchored) | Required. Must match the CI host only. |
| `reason` | string ≥ 20 chars | Required (FR-011). |
| `reviewer` | GitHub login | Required. |
| `added` | date | Required. |
| `review_by` | date ≤ added + 180 d | If expired: the entry is ignored, and the finding counts again. |

## DAST finding (sealed artifact; counts only in public)

`{rule, name, severity: info|low|medium|high|critical, url, param, evidence, account: anon|owner|viewer}`

**State**: `open` → `suppressed` (matches a valid suppression) or `fixed` (absent in a later run).
**Gate**: count of `open` with severity `high` or `critical` > 0 → fail (active depth only).

## Property target: `tests/prop/<topic>_prop.py`

| Attribute | Rule |
|-----------|------|
| Entry point | An existing function or route (FR-001). If none exists, the target goes in `deferred-targets.json`. |
| Properties | ≥ 1 `@given` per target. The rule is in the docstring. |
| Profiles | `ci`: `derandomize=True`, `max_examples=500`, deadline off. `fuzz`: random seed, time-boxed. |
| Regression cases | `@example(...)` per minimal failing input found (FR-018). |

## Fuzz corpus (encrypted cache)

- Key: `qa-fuzz-<topic>-<run_id>`, with a restore prefix of `qa-fuzz-<topic>-`.
- Content: Hypothesis example database, sealed with AES-GCM (`QA_CORPUS_KEY`).
- No plaintext corpus ever leaves the job.

## Fuzz crash (private)

`{topic, property, exception, input_repr, seed, commit, run_url}` → private repository advisory draft.

The public twin is an issue with label `qa:fuzz-triage`.
Its title is `fuzz: crash found, triage pending (#<opaque id>)` and its body is generic (FR-045).
The opaque id is a random 8-hex token, stored only in the private advisory, which links the two.
Neither the topic nor the input is public.

**State**: `open` → `triaged`, when a maintainer closes the public issue.
Closing requires a reason and a link to the advisory, which only maintainers can open (FR-044).
Target: triage within 7 days (FR-031).
**Gate**: open `qa:fuzz-triage` issues > 0 → `qa / gate` fails on `v*` tags (FR-027).

## Mutation baseline: `mutation-baseline.json`

`{ "<module path>": {"score": number 0–100, "commit": sha} }`

- It is set from the first run.
- Target (SC-006): ≥ 80% by the second run, with deferred survivors left out of the denominator. The raw score is still reported next to it.

## Equivalent mutant: `mutation-equivalents.json` (array)

| Field | Type | Rule |
|-------|------|------|
| `file` | path | Required. |
| `operator` | Cosmic Ray operator name | Required. |
| `line_sha` | SHA-256 of the stripped source line | Required. Survives line moves. |
| `occurrence` | int | Index when the same operator applies more than once on a line. |
| `reason` | string ≥ 20 chars | Required (FR-022). |

## Mutation result

Per module: `{killed, survived, equivalent, timeout, score = killed / (killed + survived)}`.
A survivor has the form `{file, line, operator, diff}`.
The public issue shows `{file, line, operator}` only. `diff` stays in the run artifact (FR-020).

If the score is below the baseline, one public issue per module with label `qa:mutation` is opened or updated.

## Formal model: `tests/formal/<protocol>/`

| Part | Rule |
|------|------|
| Header comment | Names the design document, the `INV-NN` list, the bounds and the simplifications (FR-024). |
| `MC.cfg` | Small constants, at most 2 min per change. TLC must report no violation. |
| `MC-deep.cfg` (optional) | Larger constants, for weekly runs. |
| `Broken.cfg` | Sets one `BUG_*` constant to `TRUE`. TLC must report a violation (FR-026). |

**Result**:
`{protocol, states, distinct, depth, seconds, mc: pass|fail, broken: caught|missed}`.

The model fails unless `mc = pass` and `broken = caught`.

## Authorization probe result (sealed)

`{kind: bola|bfla|bopla-assign|bopla-expose, route, method, account, expected, got}`

- Public counts per `kind`.
- **Gate**: any `got` 2xx where `expected` is 404 → high (FR-009).

## SQL home map: `sql-homes.json`

`{ "v": 1, "homes": [ {id, kind, globs, patterns} ], "excluded": [ {glob, reason} ], "crosscheck_known": [ {file, delta, reason} ] }`

| Field | Type | Rule |
|-------|------|------|
| `id` | string | Required, unique, e.g. `schema`, `owner-modules`, `conntypes`. |
| `kind` | enum `schema` \| `queries` \| `exclusive` | Required. `exclusive`: SQL text that matches any of `patterns` may appear only under `globs`. |
| `globs` | array of repo-relative globs | Required, ≥ 1. Must match only files under `gateway/app/` (FR-050). |
| `patterns` | array of regexes | Required, ≥ 1, for `exclusive`, e.g. `(?i)\bconnection_type\b`; empty otherwise. |

- Any path not matched by a home has no SQL home, e.g. `agent/`, `frontend/`, `scripts/`, `deploy/`.
- `excluded` (FR-049): test-harness paths that are not scanned. SQL home map.excluded.glob is required; SQL home map.excluded.reason is required, ≥ 20 chars. A glob MUST NOT match a file under `gateway/app/`, `agent/`, `frontend/src/` or `deploy/`, nor a file copied into the image by `Dockerfile`.
- `crosscheck_known` (T066): reviewed per-file differences between the Semgrep and `grep` call counts. SQL home map.crosscheck_known.delta is a signed int; SQL home map.crosscheck_known.reason is required, ≥ 20 chars.
- Changes only by review (CODEOWNERS, FR-033).

## SQL site (per run, in the `sql` artifact)

`{file, line, rule, status, home}`

- `rule`: `sql-call` \| `sql-text` \| `sql-formatted`.
- `status`: `in-home` \| `outside-home` \| `formatted` \| `baselined`.
- `home`: the matching home `id`, or `null`.

## SQL baseline: `sql-baseline.json` (array)

| Field | Type | Rule |
|-------|------|------|
| `file` | path | Required. |
| `rule` | `sql-text` \| `sql-call` \| `sql-formatted` | Required. |
| `line_sha` | SHA-256 of the stripped source line | Required. Survives line moves (same scheme as Equivalent mutant). |
| `occurrence` | int | Index when the same rule matches more than once on a line. |
| `reason` | string ≥ 20 chars | Required (FR-052), e.g. "table name from a fixed tuple, values use ?". |
| `defect` | bool | Required. `true` → a matching Deferred target entry with Deferred target.method `sql` must exist. |

- An entry that matches no site is reported as stale (warn), so the baseline shrinks when code is fixed.
- If `defect` is `true`: the Deferred target.target is `"{file}:{rule}:{line_sha[:12]}:{occurrence}"`, e.g. `gateway/app/x.py:sql-formatted:0a1b2c3d4e5f:0`.

## Table-owner map: `sql-owners.json`

`{ "v": 1, "tables": { "<table>": {owner, sharers} } }`

| Field | Type | Rule |
|-------|------|------|
| `owner` | module name under `gateway/app/` (no `.py`) | Required. |
| `sharers` | array of `{module, ops, reason}` | Required; may be empty. |
| `sharers[].module` | module name | Required. |
| `sharers[].ops` | array of `insert` \| `update` \| `delete` \| `ddl` | Required, ≥ 1. |
| `sharers[].reason` | string ≥ 20 chars | Required (FR-054), e.g. "migrations rewrite every table". |

- Every table in `db.py` `SCHEMA` and `MIGRATIONS` MUST be a key. A missing table is an ownership finding (`unowned`).
- Changes only by review (CODEOWNERS, FR-033).

## Ownership finding (per run, in the `sql` artifact)

`{table, module, op, file, line, kind}`

- `kind`: `foreign-write` (module is neither owner nor a sharer with that op) \| `unowned` (table not in the map) \| `unparsed` (statement sqlglot could not parse).

## Config home file: `config-homes.json`

`{ "v": 1, "readers": ["gateway/app/config.py"], "doc_exempt": [ {var, reason} ] }`

| Field | Type | Rule |
|-------|------|------|
| `readers` | array of paths | Required. Exactly `["gateway/app/config.py"]` (constitution Factor 3). |
| `doc_exempt[].var` | `WEBTERM_*` name | Required. Must be read by `config.py`. |
| `doc_exempt[].reason` | string ≥ 20 chars | Required (FR-063). |

## Config baseline: `config-baseline.json` (array)

| Field | Type | Rule |
|-------|------|------|
| `file` | path under `gateway/app/` | Required. |
| `line_sha` | SHA-256 of the stripped source line | Required. Same scheme as SQL baseline. |
| `occurrence` | int | Index when the rule matches more than once on a line. |
| `reason` | string ≥ 20 chars | Required (FR-062). |
| `deferred` | string | Required: the `target` of the matching Deferred target entry (Deferred target.method `config`). |

## Property findings baseline: `prop-findings.json` (array)

Added 2026-12-15 (maintainer: the product is tested, never fixed here). A failing property is a finding.

| Field | Type | Rule |
|-------|------|------|
| `suite` | `<topic>_prop` | Required. |
| `property` | `prop_<name>` | Required. |
| `reason` | string ≥ 20 chars | Required. |
| `deferred` | string | Required: the `target` of a Deferred target entry with method `prop`. |
| `review_by` | ISO date | Required. After it, the entry is ignored and the finding counts as new. |

- Loaded through `basefile.py` from the base branch (FR-034).
- A finding not listed → `prop` fails. A listed finding → `warn`. A listed property that passes → stale (warn).
- Fuzz crashes of listed properties are not reported again.

## Contract baseline: `api-contract-baseline.json` (array)

| Field | Type | Rule |
|-------|------|------|
| `operation` | `METHOD /path/template` | Required, e.g. `POST /api/hosts`. |
| `check` | `not_a_server_error` \| `negative_data_rejection` \| `content_type_conformance` \| `response_schema_conformance` | Required. |
| `account` | `anon` \| `owner` \| `viewer` | Required. |
| `reason` | string ≥ 20 chars | Required (FR-060). |
| `deferred` | string | Required: the `target` of the matching Deferred target entry. |
| `review_by` | ISO date | Required. After this date the entry is ignored, so its failure counts again (added 2026-12-15, as for DAST suppressions). |

- Loaded through `basefile.py` from the base branch (FR-034).
- An entry that no longer fails is reported as stale (warn).
- An entry that breaks a rule above fails the run.

## Deferred target: `deferred-targets.json` (array)

`{method: prop|mut|dast|sql|config|formal, target, reason, issue}`

These are targets that can't be reached without a code change (FR-001, FR-031).
For method `mut`, `target` is the survivor key `<file>:<operator>:<line_sha first 12 hex>:<occurrence>`, as `.qa/mut/report.json` lists it. `mutgate.py` leaves these survivors out of the SC-006 denominator only.
