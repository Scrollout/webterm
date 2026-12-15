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
