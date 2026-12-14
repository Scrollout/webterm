# Contract: QA summary table

`scripts/quality/sum.py` reads every `qa-result-*.json` file ([qa-result.schema.json](qa-result.schema.json)).
It writes the table below to `$GITHUB_STEP_SUMMARY` in CI, and to stdout for `task qa:sum`.

## Format (at most 15 lines)

```markdown
### qa · <short sha> · <pass|fail>

| Check | Status | Result | Δ baseline | Detail |
|-------|--------|--------|------------|--------|
| cov-py | ✅ | 84.21% line · 71.03% branch | −0.12 | `cov-py` |
| cov-web | ✅ | 62.40% line | +0.30 | `cov-web` |
| prop | ✅ | 7 targets · 3500 cases | — | `prop` |
| formal | ✅ | 5/5 hold · 5/5 bugs caught | — | `formal` |
| dast | ⚠️ | passive · 0 high · 2 med · contract 0 new / 210 ops | — | sealed |
| sql | ✅ | 1043 calls · 971 SQL texts · 0 new | — | `sql` |
| sql-owners | ⚠️ | 45 tables · 37 shared · 120 foreign writes | — | `sql` |
| config | ✅ | 13 env reads baselined · 0 new · 0 undocumented | — | `sql` |

agent coverage (not gated): 58.10% line
```

## Rules

- One row per result file, in the order of the `method` enum.
- Status icons: ✅ pass, ❌ fail, ⚠️ warn, ⏭️ skip.
- **Result** is the `headline` field, verbatim.
- **Δ baseline** is shown only when the result has `baseline`, and is signed to 2 decimals.
- **Detail** is the artifact name, or `sealed` when `sealed: true`.
- The title is `fail` if any row is `fail`.
- No URLs, inputs, rule names or file paths of findings appear. Public-safe by construction (FR-013, FR-017, FR-043).
- `sum.py` renders only schema fields. `headline` comes from a fixed template per method, and metrics are numbers only.
- A unit check feeds results that contain planted secret-like strings. The check fails if any planted string reaches the output.
- The weekly variant uses the title `qa-weekly`. Its rows are `fuzz`, `mut` and `formal-deep`.
