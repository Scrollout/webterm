# SCA self-test fixtures (spec 003, T015, T016)

Synthetic scanner outputs for `scagate.py --self-test`. All ids and versions are made up
(year 2099), so no real advisory or package is named.

- `pip-high.json`: a high pip advisory with a fix (fails, FR-011).
- `pip-suppressed.json` / `pip-expired.json`: high advisories with a fix, matched by an active
  and an expired entry of `suppressions.json` (pass and fail, FR-012).
- `npm-medium.json`: a moderate npm advisory (warns).
- `npm-all-dev-critical.json`: the full audit (dev included): the same moderate advisory plus a
  critical build-tool advisory with a fix (`demo-bundler`, dev only). It warns, never fails (FR-009a).
- `trivy-critical-nofix.json`: a critical image advisory without a fix (warns).
- `trivy-high-fix.json`: a high image advisory with a fix. It fails for an image built from this
  commit and warns for the published upstream image (`image.upstream` marker, FR-009b).
- `osv.json`: the offline OSV stub (advisory id → OSV record).
- `expected.json`: the cases and the status each must give.
