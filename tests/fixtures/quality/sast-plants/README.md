# SAST plants (spec 003, T005, SC-001)

Planted security bugs for `sastgate.py --self-test`. Never imported or run.

- Every plant is stored with a `.plant` suffix (e.g. `pos_path.py.plant`), so code scanners such as
  CodeQL do not report test code that is vulnerable on purpose. The self-test strips the suffix.
- Layout mirrors the product: `gateway/app/`, `agent/`, `frontend/src/`. The self-test copies this
  folder to a temp root and scans it with `QA_SAST_ROOT=<temp>`. Semgrep skips folders named `tests`.
- `pos_*` files: each line marked `PLANT: <rule>` must give that finding.
- `neg_*` files and `agent/neg_shell.py`: the safe form; must give none of the rules in `expected.json`.
- `frontend/src/excluded.test.ts`: a test file; `exclude_paths` must drop it (FR-002).
- `expected.json` lists every positive (rule, file, line) and the rules each negative must not give.
- Secret values here are fake and shaped so no secret scanner reads them as real credentials.
