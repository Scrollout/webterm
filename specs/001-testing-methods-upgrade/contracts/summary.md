# Contract: QA summary table

`scripts/quality/sum.py` reads every `qa-result-*.json` file ([qa-result.schema.json](qa-result.schema.json)).
It writes the table below to `$GITHUB_STEP_SUMMARY` in CI, and to stdout for `task qa:sum`.

## Format (at most 15 lines, plus one report link line)

```markdown
### Quality checks · <short sha> · <pass|fail>

| Check | Status | Result | vs baseline | Report |
|-------|--------|--------|-------------|--------|
| Backend test coverage | ✅ | 84.21% line · 71.03% branch | −0.12 | `coverage-backend` |
| Frontend test coverage | ✅ | 62.40% line | +0.30 | `coverage-frontend` |
| Property-based tests | ✅ | 7 targets · 3500 cases | — | `prop` |
| Formal model checks | ✅ | 5/5 hold · 5/5 bugs caught | — | `formal` |
| Live app security scan | ⚠️ | quick scan · 0 high · 2 medium · 0 new API issues | — | sealed |
| SQL query safety | ✅ | 1043 calls · 971 SQL texts · 0 new | — | `sql` |
| Database table ownership | ⚠️ | 45 tables · 37 shared · 120 foreign writes | — | `sql` |
| Config usage | ✅ | 13 env reads baselined · 0 new · 0 undocumented | — | `sql` |

Host agent test coverage (not gated): 58.10% line

Full report: artifact `qa-report` and the PR comment.
```

## Rules

- One row per result file, in the order of the `method` enum.
- **Check** is a plain label per method (`LABELS` in `sum.py`), not the method id (maintainer request 2026-12-15). The workflow and its jobs use the same plain names; job ids stay as in the plan.
- Status icons: ✅ pass, ❌ fail, ⚠️ warn, ⏭️ skip.
- **Result** is the `headline` field, verbatim.
- **Δ baseline** is shown only when the result has `baseline`, and is signed to 2 decimals.
- **Report** is the artifact name, or `sealed` when `sealed: true`.
- The title is `fail` if any row is `fail`.
- No URLs, inputs, rule names or file paths of findings appear. Public-safe by construction (FR-013, FR-017, FR-043).
- `sum.py` renders only schema fields. `headline` comes from a fixed template per method, and metrics are numbers only.
- A unit check feeds results that contain planted secret-like strings. The check fails if any planted string reaches the output.
- The last line points to the full report (spec 002 FR-009). It is not counted in the 15 lines; its blank separator is. "and the PR comment" appears only on PRs from this repository (`QA_REPORT_COMMENT=true`). Until spec 002 US2, the weekly variant has no link line.
- The weekly variant uses the title `Quality checks (weekly)`. Its rows are `fuzz`, `mut` and `formal-deep`.
