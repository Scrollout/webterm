#!/usr/bin/env python3
"""Plain HTML report of a DAST run: every alert with its routes, the API contract failures
and the access-control probes. Reads .qa/dast (dast.sh output), writes .qa/dast/security-report.html.

The report is not sealed: it is uploaded as the `security-scan` artifact so maintainers can read it.

usage: dast_html.py [--dir .qa/dast] [--out FILE]
"""
import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dastgate  # noqa: E402

RISK_NAME = {"4": "High", "3": "High", "2": "Medium", "1": "Low", "0": "Informational"}
MAX_INSTANCES = 25
CSS = """body{font:15px/1.5 system-ui,sans-serif;color:#1f2328;max-width:76rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.5rem}h2{font-size:1.25rem;margin-top:2rem;border-bottom:1px solid #d0d7de}h3{font-size:1.05rem;margin-top:1.5rem}
table{border-collapse:collapse;width:100%;margin:.5rem 0 1rem}th,td{border:1px solid #d0d7de;padding:.3rem .5rem;text-align:left;vertical-align:top}
th{background:#f6f8fa}code{font-size:.85em;word-break:break-all}.High{color:#b42318;font-weight:700}.Medium{color:#b54708;font-weight:600}
.new{color:#b42318;font-weight:700}.muted{color:#656d76}"""


def _text(v) -> str:
    """ZAP descriptions are HTML fragments: keep the text only."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(v or ""))).strip()


def _esc(v) -> str:
    return html.escape(str(v if v is not None else ""))


def _table(cols, rows) -> str:
    head = "".join(f"<th scope=\"col\">{_esc(c)}</th>" for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def alerts(d: Path, sups):
    """One entry per ZAP rule, merged across scan files and accounts."""
    by = {}
    for p in sorted(d.glob("zap-*.json")):
        m = re.match(r"zap-(passive|active-(anon|owner|viewer)(-p\d+)?)\.json$", p.name)
        if not m:
            continue
        account = m.group(2) or "anon"
        rep = dastgate.read_json(p, {}) or {}
        for site in rep.get("site", []):
            for a in site.get("alerts", []):
                rule = str(a.get("pluginid", ""))
                e = by.setdefault((rule, a.get("alert", "")), {
                    "rule": rule, "name": a.get("alert", ""), "risk": str(a.get("riskcode", "0")),
                    "confidence": a.get("confidence", ""), "cwe": a.get("cweid", ""),
                    "desc": _text(a.get("desc")), "solution": _text(a.get("solution")),
                    "reference": _text(a.get("reference")), "instances": [], "seen": set()})
                for inst in a.get("instances") or []:
                    key = (inst.get("method"), inst.get("uri"), inst.get("param"), account)
                    if key in e["seen"]:
                        continue
                    e["seen"].add(key)
                    e["instances"].append({"method": inst.get("method", ""), "uri": inst.get("uri", ""),
                                           "param": inst.get("param", ""), "evidence": inst.get("evidence", ""),
                                           "attack": inst.get("attack", ""), "account": account,
                                           "suppressed": dastgate.suppressed(rule, inst.get("uri", ""), sups)})
    out = list(by.values())
    for e in out:
        e["open"] = sum(1 for i in e["instances"] if not i["suppressed"])
    return sorted(out, key=lambda e: (-int(e["risk"]), -e["open"], e["name"]))


def render(d: Path) -> str:
    sups = dastgate.read_json(Path(dastgate.SUPPRESSIONS), []) or []
    sups = [s for s in sups if isinstance(s, dict) and "rule" in s and "url" in s]
    al = alerts(d, sups)
    depth = "active" if any(d.glob("zap-active-*.json")) else "passive"
    when = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    counts = {k: sum(1 for a in al if a["risk"] == k and a["open"]) for k in RISK_NAME}

    contract = dastgate.read_jsonl(d / "contract" / "failures.jsonl")
    base = dastgate.read_json(Path(dastgate.CONTRACT_BASELINE), []) or []
    keys = {(b.get("operation"), b.get("check"), b.get("account")) for b in base if isinstance(b, dict)}
    new = [f for f in contract if (f.get("operation"), f.get("check"), f.get("account")) not in keys]
    fixed = keys - {(f.get("operation"), f.get("check"), f.get("account")) for f in contract}
    authz = dastgate.read_jsonl(d / "authz.jsonl")
    authz_bad = [x for x in authz if x.get("severity") in ("high", "medium")]
    asum = dastgate.read_json(d / "authz-summary.json", {}) or {}

    o = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">',
         f"<title>Security scan report</title><style>{CSS}</style></head><body>",
         "<h1>Security scan report</h1>",
         f"<p class=\"muted\">Scan depth: {depth} · generated {when} · target: disposable app container built from this commit</p>",
         "<h2>1. Summary</h2>",
         _table(("Item", "Count"), [
             ['<span class="High">High alerts</span>', counts["3"]],
             ['<span class="Medium">Medium alerts</span>', counts["2"]],
             ["Low alerts", counts["1"]], ["Informational", counts["0"]],
             ['<span class="new">New API contract failures</span>', len(new)],
             ["Known API contract failures (baseline)", len(contract) - len(new)],
             ["Baseline entries that no longer fail (remove them)", len(fixed)],
             ["Access-control problems", len(authz_bad)]]),
         "<h2>2. Alerts</h2>",
         _table(("#", "Risk", "Alert", "CWE", "Open routes", "Suppressed"),
                [[f'<a href="#a{n}">{n}</a>', f'<span class="{RISK_NAME[a["risk"]]}">{RISK_NAME[a["risk"]]}</span>',
                  _esc(a["name"]), _esc(a["cwe"]), a["open"], len(a["instances"]) - a["open"]]
                 for n, a in enumerate(al, 1)])]
    for n, a in enumerate(al, 1):
        risk = RISK_NAME[a["risk"]]
        o.append(f'<h3 id="a{n}">{n}. <span class="{risk}">{risk}</span> · {_esc(a["name"])} '
                 f'<span class="muted">(ZAP rule {_esc(a["rule"])}, CWE-{_esc(a["cwe"])}, confidence {_esc(a["confidence"])})</span></h3>')
        o.append(f"<p><strong>What:</strong> {_esc(a['desc'])}</p>")
        o.append(f"<p><strong>Fix:</strong> {_esc(a['solution'])}</p>")
        rows = [[_esc(i["method"]), f"<code>{_esc(i['uri'])}</code>", _esc(i["param"]),
                 f"<code>{_esc(i['evidence'] or i['attack'])}</code>", _esc(i["account"]),
                 "suppressed (reviewed)" if i["suppressed"] else "open"]
                for i in a["instances"][:MAX_INSTANCES]]
        o.append(_table(("Method", "URL", "Parameter", "Evidence / attack", "Account", "State"), rows))
        if len(a["instances"]) > MAX_INSTANCES:
            o.append(f"<p class=\"muted\">… and {len(a['instances']) - MAX_INSTANCES} more routes.</p>")

    o.append("<h2>3. API contract test</h2>")
    o.append("<p>The API is called with generated requests from its OpenAPI description. "
             "A server error (500) or a response that breaks the description is a failure.</p>")
    o.append(_table(("Operation", "Check", "Account", "State"),
                    [[f"<code>{_esc(f.get('operation'))}</code>", _esc(f.get("check")), _esc(f.get("account")),
                      '<span class="new">NEW</span>' if f in new else "known (baseline)"]
                     for f in sorted(contract, key=lambda f: (f not in new, str(f.get("operation"))))]))
    if fixed:
        o.append("<p><strong>No longer failing (remove from the baseline):</strong></p>")
        o.append(_table(("Operation", "Check", "Account"), [[f"<code>{_esc(k[0])}</code>", _esc(k[1]), _esc(k[2])]
                                                            for k in sorted(fixed, key=str)]))

    o.append("<h2>4. Access-control probes</h2>")
    o.append(f"<p>{_esc(asum.get('probes', len(authz)))} probes: other users' objects (BOLA), admin functions as a "
             f"viewer (BFLA), mass assignment and field exposure (BOPLA).</p>")
    o.append(_table(("Severity", "Probe"), [[_esc(x.get("severity")), f"<code>{_esc(json.dumps(x, ensure_ascii=False))}</code>"]
                                           for x in authz_bad]) if authz_bad else "<p>No access-control problem found.</p>")
    o += ["</body></html>", ""]
    return "\n".join(o)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", default=".qa/dast")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    d = Path(a.dir)
    out = Path(a.out) if a.out else d / "security-report.html"
    out.write_text(render(d), encoding="utf-8")
    print(f"dast_html: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
