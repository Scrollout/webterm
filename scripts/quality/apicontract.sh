#!/bin/sh
# API contract test with Schemathesis (spec 001, T025, FR-057 to FR-060, research R17).
# Runs INSIDE the DAST helper container, started by dast.sh:
#   /repo  the checkout (read-only) · /out  .qa/dast (read-write) · /site  QA pins (PYTHONPATH)
# One run per account from /out/seed.json: anon, owner, viewer (cookie header).
#
# usage: apicontract.sh passive|active
#   passive: GET and HEAD only, --max-time 180 in total, report only
#   active:  every method, deterministic generation with a recorded seed
# Checks on: not_a_server_error, negative_data_rejection, content_type_conformance,
#   response_schema_conformance.
# Check off: status_code_conformance — FastAPI documents only 200 and 422, so every
#   401, 403 or 404 would be reported as a contract failure (noise, R17).
# Output: /out/contract/ (reports, failures.jsonl, summary.json). Counts only to the log.
set -u
depth=${1:-}
case "$depth" in passive|active) ;; *) echo "usage: $0 passive|active" >&2; exit 2 ;; esac
out=/out/contract
mkdir -p "$out"
export SCHEMATHESIS_TELEMETRY=false   # no telemetry, no upload (FR-041)
st() { python -c "from schemathesis.cli import schemathesis as c; import sys; sys.argv=['st']+sys.argv[1:]; c()" "$@"; }
checks=not_a_server_error,negative_data_rejection,content_type_conformance,response_schema_conformance
# lockout safety: the same exclusions as the ZAP plans
excl='^/api/(login|stepup|webauthn|logout|setup)'
seed=${QA_CONTRACT_SEED:-20261215}

for acct in anon owner viewer; do
    cookie=$(python - "$acct" <<'EOF'
import json, sys
d = json.load(open("/out/seed.json"))
print(d["accounts"].get(sys.argv[1], {}).get("cookie", ""))
EOF
)
    if [ "$depth" = passive ]; then
        set -- --include-method GET --include-method HEAD --max-time 60
    else
        # the seed is in each report (summary.json "seeds"), so a run can be reproduced
        set -- --seed "$seed" --generation-deterministic --max-time $(( ${QA_CONTRACT_MINUTES:-3} * 60 ))
    fi
    st run /out/openapi.json --url http://app:8000 \
        -H "Origin: http://app:8000" -H "Cookie: wt_session=$cookie" \
        --checks "$checks" --exclude-path-regex "$excl" "$@" \
        --report json --report-json-path "$out/$acct.json" --no-color \
        > "$out/$acct.log" 2>&1
    echo "apicontract: $acct done (exit $?)"
done

python - "$depth" <<'EOF'
import json, sys
depth = sys.argv[1]
# Schemathesis failure types → the check that raised them
CHECK = {"ServerError": "not_a_server_error", "AcceptedNegativeData": "negative_data_rejection",
         "UndefinedContentType": "content_type_conformance",
         "MalformedMediaType": "content_type_conformance",
         "JsonSchemaError": "response_schema_conformance",
         "MissingContentType": "content_type_conformance"}
spec = json.load(open("/out/openapi.json"))
ops = [(m.upper(), p) for p, item in spec.get("paths", {}).items() for m in item
       if m in ("get", "head", "post", "put", "patch", "delete")]
def empty(op):
    for code, r in (op.get("responses") or {}).items():
        if code.startswith("2"):
            sch = ((r.get("content") or {}).get("application/json") or {}).get("schema")
            if sch:
                return False
    return True
empty_n = sum(1 for p, item in spec["paths"].items() for m, op in item.items()
              if m in ("get", "head", "post", "put", "patch", "delete") and empty(op))
fails, tested, seeds = [], 0, {}
for acct in ("anon", "owner", "viewer"):
    try:
        rep = json.load(open(f"/out/contract/{acct}.json"))
    except (OSError, ValueError):
        continue
    tested = max(tested, int((rep.get("operations") or {}).get("tested", 0)))
    seeds[acct] = str(rep.get("seed", ""))
    for f in rep.get("failures") or []:
        check = CHECK.get(f.get("type", ""), (f.get("type") or "unknown").lower())
        for op in f.get("operations") or []:
            fails.append({"operation": op, "check": check, "account": acct})
with open("/out/contract/failures.jsonl", "w") as fh:
    for f in fails:
        fh.write(json.dumps(f) + "\n")
summary = {"depth": depth, "operations": len(ops), "tested": tested,
           "contract_failures": len(fails), "empty_response_schema": empty_n, "seeds": seeds}
json.dump(summary, open("/out/contract/summary.json", "w"))
print(f"apicontract: {len(ops)} operations · {tested} tested · {len(fails)} failures "
      f"(before baseline) · {empty_n} empty response schemas")
EOF
