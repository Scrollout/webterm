# Contract: report layout (`report.md`, `report.html`)

Both files render the same [report data](report-data.schema.json), in this order. The Markdown is GitHub-flavoured; the HTML is one self-contained file.

## 1. Header

```markdown
# Quality report · qa · pull_request · 001-branch · 1f4d98a · ⚠️ warn
Run 49568853256 · 2026-12-15 14:54 UTC · compared with main run 49565819027 (2026-12-15)
```

- If no `main` report: "no main report to compare with (<reason>)".

## 2. Overview

| Check | Status | Result | vs baseline | vs main |
|---|---|---|---|---|
| SQL query safety | ✅ pass | 0 new · 111 baselined · 2473 sites | — | +0 |

- One row per method result, in `result.METHODS` order. Labels from `sum.LABELS`. Each label links to its section.
- Status: icon **and** word (✅ pass, ⚠️ warn, ❌ fail, ⏭️ skip).

## 3. Latest weekly run (`qa` only)

| Check | Status | Result | Run |
|---|---|---|---|
| Mutation testing | ⚠️ warn | 1 module · lowest 37.31% | 2026-12-15 |

- Title gets "(stale)" when the weekly run is older than 8 days. "No weekly report available" when none.

## 4. Method sections

One `##` heading per method that ran, with the tables of [data-model.md](../data-model.md) "Detail files", cut per "Limits and order".

- A cut table ends with the row "… and N more (full list in artifact `<name>`)".
- `available: false`: one line "Detail not available: <reason>".
- Fuzz: counts only, plus open triage issues as links `#<number>`. Never a suite next to a crash.
- DAST: severity counts and coverage figures only.
- Formal: failing models show the invariant and the trace length, never the trace.
- Mutation: survivors as `file:line operator`, no diff.

## 5. Debt

- **Deferred targets**: method, target, reason, age (days), oldest first.
- **Baselines**: per file, entries, stale in this run, oldest (days).
- **Review overdue**: entries with `review_by` in the past.

## 6. Footer

"Public-safe report: counts, paths, lines and names only. Sealed detail stays in sealed artifacts." plus the builder version.

## HTML rules

- One file. Inline `<style>`, no `<script>`, no `<link>`, no `<img>`, no web font, no external URL except `https://github.com/<repo>/...` run and issue links.
- `lang="en"`, one `<h1>`, sections as `<h2>`, tables with `<caption>` and `<th scope="col">`.
- Status shown as text plus icon; colours meet 4.5:1 contrast; readable at 200% zoom; prints on A4 without cut columns.

## Markdown rules

- Lists longer than 10 rows sit in `<details><summary>Title (N)</summary>` blocks.
- No raw HTML other than `<details>`, `<summary>` and the comment marker.
