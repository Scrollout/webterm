# DAST gate self-test fixtures

Synthetic inputs for `scripts/quality/dastgate.py --self-test` (spec 001, T031).
They contain no real host, URL or secret: `app:8000` is the scan network's container name.

- `vulnerable/`: one open high ZAP alert and one BOLA hit (Viewer got 200 where 404 was expected). The gate must exit 1.
- `clean/`: the same alert, suppressed by a valid entry with an exact rule-id match, and the BOLA probe answered 404. The gate must exit 0.

The self-test also feeds invalid suppressions (empty reason, URL not anchored to the CI host, expired `review_by`) and checks that the gate rejects them.
