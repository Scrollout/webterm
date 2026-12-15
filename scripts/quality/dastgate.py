#!/usr/bin/env python3
"""DAST gate (spec 001, User Story 2, FR-009 to FR-013, FR-059, SC-003, SC-013).

Reads the scan output in .qa/dast/ and decides:

- ZAP alerts (zap-passive.json, zap-active-<account>[-p<N>].json), mapped to severities
  info|low|medium|high and to the account of the pass;
- suppressions from tests/fixtures/quality/dast-suppressions.json, read from the
  base branch (basefile.py). A file with an invalid entry (missing field, reason
  under 20 chars, URL not anchored to the CI host, review_by more than 180 days
  after added) is rejected: the gate fails. An expired entry is ignored, so its
  finding counts again (data-model.md). A suppression matches one rule id exactly;
- authorization probes (authz.jsonl): every `high` counts as an open high;
- the contract test (contract/summary.json, contract/failures.jsonl): an
  unbaselined `not_a_server_error` fails an active run; other unbaselined
  failures count as medium;
- route coverage: HTTP routes seen in ZAP's history (zap-*.har) against
  routes.json (target ≥ 90%), WebSocket coverage from ws-summary.json (100%),
  and requests to undeclared /api/ paths ("unknown inventory", warn).

Active depth fails on any open high, an authz high or an unbaselined server
error. Passive depth reports only (warn at most).

usage: dastgate.py --depth passive|active [--dir D] [--suppressions FILE] [--sealed]
       dastgate.py --self-test
Exit: 0 pass or warn · 1 fail · 2 input missing.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import basefile  # noqa: E402
import result  # noqa: E402

SUPPRESSIONS = "tests/fixtures/quality/dast-suppressions.json"
CONTRACT_BASELINE = "tests/fixtures/quality/api-contract-baseline.json"
SELFTEST = ROOT / "tests" / "fixtures" / "quality" / "dast-selftest"
CI_HOST = "http://app:8000"
RISK = {"0": "info", "1": "low", "2": "medium", "3": "high", "4": "critical"}
REQUIRED = ("rule", "url", "reason", "reviewer", "added", "review_by")


class GateInputError(Exception):
    pass


# ── suppressions ──────────────────────────────────────────────────────────────────────────
def check_suppressions(entries, today=None):
    """Return (valid, expired, errors). errors non-empty → the file is rejected."""
    today = today or dt.date.today()
    valid, expired, errors = [], [], []
    if not isinstance(entries, list):
        return [], [], ["the file must hold a JSON array"]
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or any(k not in e for k in REQUIRED):
            errors.append(f"entry {i}: missing field")
            continue
        if not isinstance(e["reason"], str) or len(e["reason"].strip()) < 20:
            errors.append(f"entry {i}: reason shorter than 20 characters (FR-011)")
        url = e["url"]
        if not isinstance(url, str) or not url.startswith("^" + CI_HOST.replace(".", r"\.")) \
                and not url.startswith("^" + CI_HOST):
            errors.append(f"entry {i}: url must be anchored to {CI_HOST}")
        else:
            try:
                re.compile(url)
            except re.error:
                errors.append(f"entry {i}: url is not a valid regex")
        if not str(e["rule"]).strip() or not str(e["reviewer"]).strip():
            errors.append(f"entry {i}: empty rule or reviewer")
        try:
            added = dt.date.fromisoformat(str(e["added"]))
            review_by = dt.date.fromisoformat(str(e["review_by"]))
        except ValueError:
            errors.append(f"entry {i}: added and review_by must be YYYY-MM-DD")
            continue
        if review_by > added + dt.timedelta(days=180):
            errors.append(f"entry {i}: review_by more than 180 days after added")
        elif review_by < today:
            expired.append(e)
        else:
            valid.append(e)
    return valid, expired, errors


def suppressed(alert_rule: str, uri: str, sups) -> bool:
    return any(str(s["rule"]) == str(alert_rule) and re.fullmatch(s["url"], uri) for s in sups)


# ── inputs ────────────────────────────────────────────────────────────────────────────────
def zap_findings(d: Path):
    out = []
    for p in sorted(d.glob("zap-*.json")):
        m = re.match(r"zap-(passive|active-(anon|owner|viewer)(-p\d+)?)\.json$", p.name)
        if not m:
            continue
        account = m.group(2) or "anon"
        rep = json.loads(p.read_text(encoding="utf-8"))
        for site in rep.get("site", []):
            for a in site.get("alerts", []):
                sev = RISK.get(str(a.get("riskcode", "0")), "info")
                for inst in a.get("instances") or [{}]:
                    out.append({"rule": str(a.get("pluginid", "")), "name": a.get("alert", ""),
                                "severity": sev, "url": inst.get("uri", ""),
                                "param": inst.get("param", ""), "account": account})
    return out


def read_jsonl(p: Path):
    if not p.is_file():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def coverage(d: Path, pattern: str = "zap-*.har"):
    """(routes_pct, unknown_inventory) from ZAP's HAR history against routes.json."""
    routes = read_json(d / "routes.json")
    if not routes:
        return None, 0
    pats = [(r["method"], re.compile("^" + re.sub(r"\\\{\w+\\\}", "[^/]+", re.escape(r["path"])) + "$"),
             r["method"] + " " + r["path"]) for r in routes["http"]]
    seen, unknown = set(), set()
    for har in d.glob(pattern):
        doc = read_json(har, {}) or {}
        for e in doc.get("log", {}).get("entries", []):
            req = e.get("request", {})
            u = re.sub(r"^https?://[^/]+", "", req.get("url", "")).split("?")[0]
            hit = [key for m, rx, key in pats if m == req.get("method") and rx.match(u)]
            if hit:
                seen.update(hit)
            elif (u.startswith("/api/") and not any(rx.match(u) for _, rx, _ in pats)
                  and e.get("response", {}).get("status") not in (0, 401, 404, 405)):
                # a path outside the inventory that answers: a shadow route (FR-058).
                # Other methods on known paths (405) and invented paths (404) are not.
                unknown.add(u)
    total = len(pats)
    return (round(100.0 * len(seen) / total, 2) if total else 100.0), len(unknown)


# ── the decision ──────────────────────────────────────────────────────────────────────────
CHECKS = ("not_a_server_error", "negative_data_rejection", "content_type_conformance",
          "response_schema_conformance")
ACCOUNTS = ("anon", "owner", "viewer")
DEFERRED = "tests/fixtures/quality/deferred-targets.json"


def check_baseline(entries, deferred_targets, today=None):
    """Return (active entries, expired count, errors) for the contract baseline.

    Every entry needs operation, check, account, a reason of 20+ characters, a `deferred`
    target that exists (method dast) and a `review_by` date. An expired entry is ignored,
    so its failure counts again (the same rule as suppressions).
    """
    today = today or dt.date.today()
    targets = {t.get("target") for t in deferred_targets or [] if isinstance(t, dict)
               and t.get("method") == "dast"}
    ok, expired, errors = [], 0, []
    if not isinstance(entries, list):
        return [], 0, ["the contract baseline is not a JSON array"]
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            errors.append(f"baseline entry {i}: not an object")
            continue
        if not re.match(r"^(GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS) /\S*$", str(e.get("operation", ""))):
            errors.append(f"baseline entry {i}: bad operation")
        elif e.get("check") not in CHECKS or e.get("account") not in ACCOUNTS:
            errors.append(f"baseline entry {i}: bad check or account")
        elif len(str(e.get("reason", "")).strip()) < 20:
            errors.append(f"baseline entry {i}: reason shorter than 20 characters")
        elif e.get("deferred") not in targets:
            errors.append(f"baseline entry {i}: deferred target not in {DEFERRED}")
        else:
            try:
                review_by = dt.date.fromisoformat(str(e.get("review_by")))
            except ValueError:
                errors.append(f"baseline entry {i}: bad review_by date")
                continue
            if review_by < today:
                expired += 1
            else:
                ok.append(e)
    return ok, expired, errors


def evaluate(d: Path, depth: str, sups_raw, contract_baseline=(), today=None, deferred_targets=None):
    """Return (status, metrics, notes). Raises GateInputError for missing scan output."""
    notes = []
    sups, expired, errors = check_suppressions(sups_raw, today)
    if errors:
        return "fail", {"suppression_errors": len(errors)}, ["suppressions rejected: " + e for e in errors]
    if expired:
        notes.append(f"{len(expired)} expired suppression(s) ignored")
    if deferred_targets is not None:
        contract_baseline, b_expired, b_errors = check_baseline(contract_baseline, deferred_targets, today)
        if b_errors:
            return "fail", {"baseline_errors": len(b_errors)}, ["contract baseline rejected: " + e for e in b_errors]
        if b_expired:
            notes.append(f"{b_expired} expired contract baseline entr(y/ies) ignored")
    findings = zap_findings(d)
    if not findings and not list(d.glob("zap-*.json")):
        raise GateInputError("no ZAP report in " + str(d))
    counts = {k: 0 for k in ("info", "low", "medium", "high", "critical")}
    n_supp = 0
    for f in findings:
        if suppressed(f["rule"], f["url"], sups):
            n_supp += 1
        else:
            counts[f["severity"]] += 1
    authz = read_jsonl(d / "authz.jsonl")
    authz_high = sum(1 for x in authz if x.get("severity") == "high")
    authz_med = sum(1 for x in authz if x.get("severity") == "medium")
    counts["medium"] += authz_med

    csum = read_json(d / "contract" / "summary.json", {}) or {}
    fails = read_jsonl(d / "contract" / "failures.jsonl")
    keys = {(b.get("operation"), b.get("check"), b.get("account")) for b in contract_baseline}
    new5xx = new_other = baselined = 0
    for f in fails:
        if (f.get("operation"), f.get("check"), f.get("account")) in keys:
            baselined += 1
        elif f.get("check") == "not_a_server_error":
            new5xx += 1
        else:
            new_other += 1
    counts["medium"] += new_other
    if depth == "active":
        failing = {(f.get("operation"), f.get("check"), f.get("account")) for f in fails}
        stale = len(keys - failing)
        if stale:
            # the baseline should shrink once code is fixed (data-model: stale → warn)
            notes.append(f"{stale} contract baseline entr(y/ies) no longer fail: remove them")
    routes_pct, unknown = coverage(d)
    ws = read_json(d / "ws-summary.json", {}) or {}
    metrics = {"high": counts["high"] + counts["critical"] + authz_high,
               "medium": counts["medium"], "low": counts["low"], "info": counts["info"],
               "suppressed": n_supp, "authz_high": authz_high, "authz_probes": len(authz),
               "operations": int(csum.get("operations", 0)),
               "contract_failures": new5xx + new_other, "contract_baselined": baselined,
               "contract_5xx": new5xx,
               "empty_response_schema": int(csum.get("empty_response_schema", 0)),
               "ws_pct": float(ws.get("ws_pct", 0.0)), "unknown_inventory": unknown,
               "active": 1 if depth == "active" else 0}
    if routes_pct is not None:
        metrics["routes_pct"] = routes_pct

    status = "pass"
    if metrics["high"] or new5xx:
        status = "fail" if depth == "active" else "warn"
    elif metrics["medium"] or unknown or (routes_pct is not None and routes_pct < 90) \
            or metrics["ws_pct"] < 100:
        status = "warn"
    if depth == "active" and routes_pct is not None and routes_pct < 90:
        notes.append(f"HTTP route coverage {routes_pct}% is below 90% (SC-003)")
    if metrics["ws_pct"] < 100:
        notes.append("WebSocket coverage is below 100% (SC-003)")
    return status, metrics, notes


SCAN = {"passive": "quick scan", "active": "full scan"}


def headline(depth, m) -> str:
    """Plain words, ≤ 60 chars, e.g. "full scan · 0 high · 3 medium · 0 new API issues"."""
    h = f"{SCAN.get(depth, depth)} · {m['high']} high · {m['medium']} medium"
    if m.get("operations"):
        h += f" · {m['contract_failures']} new API issues"
    return h[:60]


def self_test() -> int:
    """The gate must be able to fail (spec US2 Independent Test)."""
    ok = True
    v = SELFTEST / "vulnerable"
    c = SELFTEST / "clean"
    today = dt.date(2026, 12, 15)
    st, m, _ = evaluate(v, "active", read_json(v / "suppressions.json", []), today=today)
    ok &= st == "fail" and m["high"] >= 2
    st, m, _ = evaluate(c, "active", read_json(c / "suppressions.json", []), today=today)
    ok &= st in ("pass", "warn") and m["high"] == 0 and m["suppressed"] == 1
    good = read_json(c / "suppressions.json", [])[0]
    bad_sets = [
        [dict(good, reason="")],                                     # empty reason
        [dict(good, reason="too short")],                            # short reason
        [dict(good, url="^https://example.com/.*")],                 # foreign host
        [dict(good, url="http://app:8000/.*")],                      # not anchored
        [dict(good, review_by="2027-12-31")],                        # > 180 days
        [{k: v2 for k, v2 in good.items() if k != "reviewer"}],      # missing field
    ]
    for bad in bad_sets:
        st, _, notes = evaluate(c, "active", bad, today=today)
        ok &= st == "fail" and any("rejected" in n for n in notes)
    # expired: ignored, so the planted high counts again
    st, m, _ = evaluate(c, "active", [dict(good, review_by="2026-12-01")], today=today)
    ok &= st == "fail" and m["high"] == 1
    # a suppression never matches another rule
    st, m, _ = evaluate(c, "active", [dict(good, rule="10021")], today=today)
    ok &= st == "fail"
    # passive depth reports only
    st, _, _ = evaluate(v, "passive", [], today=today)
    ok &= st == "warn"
    # contract baseline: a valid entry passes, a bad one is rejected, an expired one is ignored
    dts = [{"method": "dast", "target": "integer overflow"}]
    b = {"operation": "GET /api/x", "check": "not_a_server_error", "account": "owner",
         "reason": "planted baseline entry for the self-test", "deferred": "integer overflow",
         "review_by": "2027-03-15"}
    good_b, n_exp, errs = check_baseline([b], dts, today)
    ok &= len(good_b) == 1 and not n_exp and not errs
    for bad in (dict(b, reason="short"), dict(b, deferred="unknown"), dict(b, check="x"),
                dict(b, review_by="soon"), dict(b, operation="x")):
        ok &= bool(check_baseline([bad], dts, today)[2])
    ok &= check_baseline([dict(b, review_by="2026-12-01")], dts, today)[:2] == ([], 1)
    print(f"dastgate: self-test {'ok' if ok else 'FAILED'} (vulnerable fails, clean passes, "
          f"6 bad suppression files rejected, expiry and rule match checked, "
          f"5 bad baseline entries rejected, baseline expiry checked)")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DAST gate.")
    ap.add_argument("--depth", choices=("passive", "active"))
    ap.add_argument("--dir", default=str(ROOT / ".qa" / "dast"))
    ap.add_argument("--suppressions", help="read this file instead of the base-branch copy")
    ap.add_argument("--sealed", action="store_true", help="the detail artifact is sealed")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    if not a.depth:
        ap.error("give --depth or --self-test")
    try:
        if a.suppressions:
            sups = json.loads(Path(a.suppressions).read_text(encoding="utf-8"))
        else:
            sups = json.loads(basefile.read(SUPPRESSIONS, allow_missing=True))
        cbase = json.loads(basefile.read(CONTRACT_BASELINE, allow_missing=True))
        deferred = json.loads(basefile.read(DEFERRED, allow_missing=True))
        status, metrics, notes = evaluate(Path(a.dir), a.depth, sups, cbase, deferred_targets=deferred)
    except basefile.BaseFileError as e:
        print(f"dastgate: {e}", file=sys.stderr)
        return 2
    except (GateInputError, ValueError, OSError) as e:
        # an incomplete scan must show as a failed check, not as a missing row
        print(f"dastgate: input missing or unreadable: {type(e).__name__}", file=sys.stderr)
        result.write_result("dast", "fail", f"{SCAN.get(a.depth, a.depth)} incomplete", {"active": int(a.depth == "active")},
                            artifact="security-scan", sealed=a.sealed)
        return 2
    for n in notes:
        print(f"dastgate: {n}")
    print("dastgate: " + " · ".join(f"{k}={v}" for k, v in sorted(metrics.items())))
    result.write_result("dast", status, headline(a.depth, metrics), metrics,
                        artifact="security-scan", sealed=a.sealed)
    print(f"dastgate: {status}")
    return 1 if status == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
