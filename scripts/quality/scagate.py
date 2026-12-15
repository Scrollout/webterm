#!/usr/bin/env python3
"""SCA gate (spec 003, T016, T018, FR-008 to FR-014, research R5 to R7).

Reads the raw outputs that sca.sh writes to a scan folder:

    pip.json      pip-audit --no-deps -r gateway/requirements.lock --format json
    npm.json      npm audit --omit=dev --json        (frontend, shipped packages)
    npm-all.json  npm audit --json                    (frontend, dev included: build tools, FR-009a)
    npm-lock.json frontend/package-lock.json          (installed versions for npm findings)
    trivy.json    trivy image --scanners vuln --format json   (product image; main/tags/weekly)
    image.skip    present when the image scan was not requested (scan state "not_run")
    image.upstream  present when trivy.json is the published upstream image, not this commit
                  (scan state "upstream", FR-009b): its advisories are counted but never block

A missing or unreadable output is "not measured": a warning, never a pass (FR-013).
pip-audit gives no severity: it comes from OSV (database_specific.severity, also via a GHSA
alias). If OSV cannot be reached the severity is "unknown", counted as high when a fix exists.

Build tools (FR-009a): advisories that only the full npm audit (dev included) reports are
ecosystem `npm-dev`. They are listed and counted apart (build_tools, build_tools_high) and warn;
they never fail the check.

Rules (FR-011, FR-012): an unsuppressed critical/high (or unknown) advisory with a fixed version
in a shipped package fails; any other unsuppressed advisory, a not-measured scan or an expired suppression warns.
Suppressions: tests/fixtures/quality/sca-suppressions.json, read from the base branch, checked
like deps-suppressions.json (spec 002 FR-020); an entry past its review date is not applied.

Writes result `sca`, .qa/sca/report.json (contracts/sca-report.schema.json) and the plain
.qa/sca/sca-report.html. Package names, versions and advisory ids are public data.

usage: scagate.py --scan-dir DIR [--out .qa/sca]
       scagate.py --self-test
Exit: 0 pass/warn · 1 fail · 2 malformed suppression file or result.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import deps_report  # noqa: E402
import result  # noqa: E402

SUPPRESSIONS = "tests/fixtures/quality/sca-suppressions.json"
SELFTEST = ROOT / "tests" / "fixtures" / "quality" / "sca-selftest"
SEVERITIES = ("critical", "high", "medium", "low", "unknown")
ECOSYSTEMS = ("pip", "npm", "npm-dev", "image")
SCA_ID = re.compile(r"^(CVE-\d{4}-\d{4,}|GHSA(-[23456789cfghjmpqrvwx]{4}){3}|PYSEC-\d{4}-\d+"
                    r"|(DSA|DLA)-\d{3,5}-\d{1,3}|USN-\d{3,5}-\d{1,3}|ALAS\d*-\d{4}-\d{3,5}"
                    r"|RHSA-\d{4}:\d{3,5})$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]{3,60}$")
_GHSA_URL = re.compile(r"/advisories/(GHSA(?:-[23456789cfghjmpqrvwx]{4}){3})")
OSV_URL = "https://api.osv.dev/v1/vulns/"


class Bad(Exception):
    """Malformed suppression file (exit 2)."""


def today() -> dt.date:
    v = os.environ.get("QA_TODAY", "")
    return dt.date.fromisoformat(v) if v else dt.datetime.now(dt.timezone.utc).date()


def _s(v, n=120):
    return v.strip()[:n] if isinstance(v, str) and v.strip() else None


def _sev(v) -> str:
    v = (v or "").strip().lower()
    v = {"moderate": "medium"}.get(v, v)
    return v if v in SEVERITIES else "unknown"


def _load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- OSV ----------

class Osv:
    """OSV lookups, one per id per run. fetch(id) returns a record or raises OSError."""

    def __init__(self, fetch=None):
        self.cache, self.fetch, self.failed = {}, fetch or self._http, 0

    @staticmethod
    def _http(vid):
        req = urllib.request.Request(OSV_URL + vid, headers={"User-Agent": "qa-sca"})
        with urllib.request.urlopen(req, timeout=15) as r:  # fixed https host, id checked by caller
            return json.loads(r.read())

    def record(self, vid):
        if not _SAFE_ID.match(vid):
            return None
        if vid not in self.cache:
            try:
                self.cache[vid] = self.fetch(vid)
            except (OSError, ValueError, urllib.error.URLError):
                self.failed += 1
                self.cache[vid] = None
        return self.cache[vid]

    def severity(self, vid, aliases):
        """database_specific.severity of the record or of a GHSA alias; else unknown."""
        title = None
        for cand in [vid] + [a for a in aliases if a.startswith("GHSA-")]:
            rec = self.record(cand)
            if not isinstance(rec, dict):
                continue
            title = title or _s(rec.get("summary"), 300)
            sev = (rec.get("database_specific") or {}).get("severity")
            if sev:
                return _sev(sev), title
            for a in rec.get("aliases") or []:
                if a.startswith("GHSA-") and a not in aliases and a != cand:
                    aliases = aliases + [a]
                    r2 = self.record(a)
                    sev = ((r2 or {}).get("database_specific") or {}).get("severity") if isinstance(r2, dict) else None
                    if sev:
                        return _sev(sev), title or _s((r2 or {}).get("summary"), 300)
        return "unknown", title


# ---------- parsers (data-model.md "SCA finding") ----------

def pip_findings(d, osv: Osv):
    out = []
    for dep in (d.get("dependencies") or []) if isinstance(d, dict) else []:
        for v in (dep.get("vulns") or []) if isinstance(dep, dict) else []:
            vid = _s(v.get("id"), 60) if isinstance(v, dict) else None
            if not vid or not _SAFE_ID.match(vid):
                continue
            aliases = [a for a in v.get("aliases") or [] if isinstance(a, str) and _SAFE_ID.match(a)]
            sev, title = osv.severity(vid, aliases)
            fix = [x for x in v.get("fix_versions") or [] if isinstance(x, str)]
            out.append({"ecosystem": "pip", "package": _s(dep.get("name")), "version": _s(dep.get("version"), 60),
                        "id": vid, "aliases": aliases, "severity": sev,
                        "fixed_in": ", ".join(fix)[:60] or None, "title": title or ""})
    return out


def npm_findings(d, lock):
    """One finding per advisory (via entry with a url) of each vulnerable package."""
    pkgs = (lock or {}).get("packages") or {} if isinstance(lock, dict) else {}
    out = []
    vulns = d.get("vulnerabilities") if isinstance(d, dict) else None
    for name, v in (vulns.items() if isinstance(vulns, dict) else []):
        if not isinstance(v, dict):
            continue
        fix = v.get("fixAvailable")
        fixed = (f"{fix.get('name')} {fix.get('version')}" if isinstance(fix, dict) and fix.get("version")
                 else "npm audit fix" if fix is True else None)
        node = (v.get("nodes") or [f"node_modules/{name}"])[0]
        version = _s((pkgs.get(node) or {}).get("version"), 60) or ""
        advisories = [x for x in v.get("via") or [] if isinstance(x, dict) and x.get("url")]
        if not advisories:
            continue  # vulnerable only through another package: listed under that package
        for a in advisories:
            m = _GHSA_URL.search(str(a.get("url")))
            vid = m.group(1) if m else f"NPM-{a.get('source')}"
            if not _SAFE_ID.match(vid):
                continue
            out.append({"ecosystem": "npm", "package": _s(name), "version": version, "id": vid, "aliases": [],
                        "severity": _sev(a.get("severity") or v.get("severity")),
                        "fixed_in": _s(fixed, 60), "title": _s(a.get("title"), 300) or ""})
    return out


def trivy_findings(d):
    out = []
    for r in (d.get("Results") or []) if isinstance(d, dict) else []:
        for v in (r.get("Vulnerabilities") or []) if isinstance(r, dict) else []:
            vid = _s(v.get("VulnerabilityID"), 60) if isinstance(v, dict) else None
            if not vid or not _SAFE_ID.match(vid):
                continue
            out.append({"ecosystem": "image", "package": _s(v.get("PkgName")),
                        "version": _s(v.get("InstalledVersion"), 60) or "", "id": vid, "aliases": [],
                        "severity": _sev(v.get("Severity")), "fixed_in": _s(v.get("FixedVersion"), 60),
                        "title": _s(v.get("Title"), 300) or ""})
    return out


# ---------- gate ----------

def load_suppressions(on: dt.date, text=None):
    try:
        return deps_report.suppressions(today=on, text=text, path=SUPPRESSIONS,
                                        ecosystems=ECOSYSTEMS, id_re=SCA_ID)
    except deps_report.Malformed as e:
        raise Bad(f"sca-suppressions.json: {e}") from None


def apply_suppressions(findings, applied):
    for f in findings:
        ids = {f["id"], *f.get("aliases", [])}
        f["suppressed"] = any(e["ecosystem"] == f["ecosystem"] and e["package"].lower() == (f["package"] or "").lower()
                              and ({e["id"], *(e.get("aliases") or [])} & ids) for e in applied)


def evaluate(scan_dir: Path, osv: Osv, applied, expired):
    scans, findings = {}, []
    pip = _load(scan_dir / "pip.json")
    if isinstance(pip, dict) and "dependencies" in pip:
        scans["pip"] = "ok"
        findings += pip_findings(pip, osv)
    else:
        scans["pip"] = "not_measured"
    npm = _load(scan_dir / "npm.json")
    if isinstance(npm, dict) and "vulnerabilities" in npm and "error" not in npm:
        scans["npm"] = "ok"
        findings += npm_findings(npm, _load(scan_dir / "npm-lock.json"))
    else:
        scans["npm"] = "not_measured"
    full = _load(scan_dir / "npm-all.json")
    if isinstance(full, dict) and "vulnerabilities" in full and "error" not in full:
        scans["npm_dev"] = "ok"
        shipped = {(f["package"], f["id"]) for f in findings if f["ecosystem"] == "npm"}
        for f in npm_findings(full, _load(scan_dir / "npm-lock.json")):
            if (f["package"], f["id"]) not in shipped:
                f["ecosystem"] = "npm-dev"
                findings.append(f)
    else:
        scans["npm_dev"] = "not_measured"
    if (scan_dir / "image.skip").exists():
        scans["image"] = "not_run"
    else:
        img = _load(scan_dir / "trivy.json")
        if isinstance(img, dict) and "Results" in img or (isinstance(img, dict) and img.get("SchemaVersion")):
            scans["image"] = "upstream" if (scan_dir / "image.upstream").exists() else "ok"
            findings += trivy_findings(img)
        else:
            scans["image"] = "not_measured"
    seen, uniq = set(), []
    for f in findings:  # pip-audit can list one advisory twice for a package
        k = (f["ecosystem"], f["package"], f["version"], f["id"])
        if f["package"] and k not in seen:
            seen.add(k)
            uniq.append(f)
    findings = uniq
    apply_suppressions(findings, applied)
    findings.sort(key=lambda f: (f["suppressed"], SEVERITIES.index(f["severity"]), f["ecosystem"], f["package"], f["id"]))
    open_ = [f for f in findings if not f["suppressed"]]
    shipped = [f for f in open_ if f["ecosystem"] != "npm-dev"]
    dev = [f for f in open_ if f["ecosystem"] == "npm-dev"]
    m = {s: sum(f["severity"] == s for f in shipped) for s in SEVERITIES}
    m.update(build_tools=len(dev), build_tools_high=sum(f["severity"] in ("critical", "high") for f in dev),
             suppressed=sum(f["suppressed"] for f in findings), expired=len(expired),
             not_measured=sum(v == "not_measured" for v in scans.values()),
             image_scanned=1 if scans["image"] == "ok" else 0,
             image_upstream=1 if scans["image"] == "upstream" else 0,
             image_open=sum(f["ecosystem"] == "image" for f in shipped))
    # the upstream image is not this commit (FR-009b): it never blocks
    blocking = [f for f in shipped if f["fixed_in"] and f["severity"] in ("critical", "high", "unknown")
                and not (f["ecosystem"] == "image" and scans["image"] == "upstream")]
    if blocking:
        status = "fail"
    elif open_ or m["not_measured"] or expired:
        status = "warn"
    else:
        status = "pass"
    return {"status": status, "metrics": m, "scans": scans, "findings": findings, "blocking": blocking}


def headline(r) -> str:
    m = r["metrics"]
    total = sum(m[s] for s in SEVERITIES)
    h = f"{m['critical']} critical · {m['high']} high · {total} open"
    extra = []
    if m["not_measured"]:
        extra.append(f"{m['not_measured']} not measured")
    elif r["scans"]["image"] == "not_run":
        extra.append("no image")
    elif r["scans"]["image"] == "upstream":
        extra.append("upstream image")
    if m["build_tools"]:
        extra.append(f"{m['build_tools']} build tools")
    for x in extra:  # whole parts only: never cut a word (result.py limit 60)
        if len(h) + 3 + len(x) <= 60:
            h += " · " + x
    return h


def report_doc(r) -> dict:
    keys = ("ecosystem", "package", "version", "id", "aliases", "severity", "fixed_in", "title", "suppressed")
    return {"scans": r["scans"], "findings": [{k: f[k] for k in keys} for f in r["findings"]]}


CSS = """body{font:15px/1.5 system-ui,sans-serif;color:#1f2328;max-width:76rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.5rem}h2{font-size:1.25rem;margin-top:2rem;border-bottom:1px solid #d0d7de}
table{border-collapse:collapse;width:100%;margin:.5rem 0 1rem}th,td{border:1px solid #d0d7de;padding:.3rem .5rem;text-align:left;vertical-align:top}
th{background:#f6f8fa}code{font-size:.85em}.critical,.high,.fail{color:#b42318;font-weight:700}.medium,.warn{color:#b54708;font-weight:600}
.muted{color:#656d76}.pass{color:#1a7f37;font-weight:700}"""
SCAN_NAME = {"pip": "Backend packages (gateway/requirements.lock)", "npm": "Frontend packages (shipped)",
             "npm_dev": "Frontend build tools (dev only; warn, never block)",
             "image": "Product image (OS and language packages)"}
SCAN_STATE = {"ok": "scanned", "not_measured": "NOT MEASURED (scan failed or no data)",
              "not_run": "not scanned in this run (main, tags and weekly only)",
              "upstream": "published upstream image scanned (not this commit: warns, never blocks)"}
VERDICT = {"pass": "No open vulnerable dependency.",
           "warn": "Nothing that blocks a release; some items need a look.",
           "fail": "A critical or high advisory has a fix: upgrade the package, or add a reviewed suppression."}


def render_html(r) -> str:
    e = lambda v: html.escape(str(v if v is not None else ""))  # noqa: E731
    st, m = r["status"], r["metrics"]

    def table(cols, rows):
        head = "".join(f'<th scope="col">{e(c)}</th>' for c in cols)
        body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    def rows(items):
        return [[f'<span class="{e(f["severity"])}">{e(f["severity"])}</span>', e(f["ecosystem"]),
                 f'<code>{e(f["package"])}</code>', e(f["version"]),
                 f'<code>{e(f["id"])}</code>' + (f'<br><span class="muted">{e(", ".join(f["aliases"]))}</span>'
                                                 if f.get("aliases") else ""),
                 e(f["title"]), e(f["fixed_in"] or "no fix yet")] for f in items]

    open_ = [f for f in r["findings"] if not f["suppressed"] and f["ecosystem"] != "npm-dev"]
    dev = [f for f in r["findings"] if not f["suppressed"] and f["ecosystem"] == "npm-dev"]
    sup = [f for f in r["findings"] if f["suppressed"]]
    cols = ["Severity", "Where", "Package", "Installed", "Advisory", "What it is", "Fixed in"]
    out = ["<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
           "<title>Dependency vulnerabilities (SCA) report</title>", f"<style>{CSS}</style></head><body>",
           "<h1>Dependency vulnerabilities (SCA) report</h1>",
           "<p class=\"muted\">Known vulnerabilities in the packages the product ships: backend lock file, "
           "frontend lock file and, on main, tags and the weekly run, the product image.</p>",
           f'<p class="{e(st)}">Result: {e(st.upper())}. {e(VERDICT[st])}</p>',
           table(["Critical", "High", "Medium", "Low", "Unknown", "Build tools", "Suppressed", "Expired suppressions"],
                 [[e(m["critical"]), e(m["high"]), e(m["medium"]), e(m["low"]), e(m["unknown"]),
                   e(m["build_tools"]), e(m["suppressed"]), e(m["expired"])]]),
           "<h2>What was scanned</h2>",
           table(["Scan", "State"], [[e(SCAN_NAME[k]), e(SCAN_STATE[v])] for k, v in r["scans"].items()]),
           f"<h2>Open advisories ({len(open_)})</h2>",
           "<p>Fix: upgrade the package to the version in \"Fixed in\" (for the image: rebuild on a "
           "patched base image). Critical or high with a fix blocks the release.</p>",
           table(cols, rows(open_)) if open_ else "<p>None.</p>",
           f"<h2>Build tools ({len(dev)})</h2>",
           "<p>Packages used only to build and test the frontend (vite, vitest, esbuild …). They do not ship "
           "in the product, but they run on developer machines and in CI. They warn and never block a "
           "release. Fix: upgrade them in <code>frontend/package.json</code>.</p>",
           table(cols, rows(dev)) if dev else "<p>None.</p>"]
    if sup:
        out += [f"<h2>Suppressed after review ({len(sup)})</h2>", table(cols, rows(sup))]
    out.append("</body></html>\n")
    return "\n".join(out)


def gate(scan_dir: Path, out: Path, osv: Osv | None = None, on=None, qa_dir=None, quiet=False, supp_text=None):
    t0 = time.monotonic()
    on = on or today()
    applied, expired = load_suppressions(on, supp_text)
    osv = osv or Osv()
    r = evaluate(scan_dir, osv, applied, expired)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report_doc(r), indent=1) + "\n", encoding="utf-8")
    (out / "sca-report.html").write_text(render_html(r), encoding="utf-8")
    result.write_result("sca", r["status"], headline(r), r["metrics"], artifact="sca-report",
                        seconds=round(time.monotonic() - t0), out_dir=qa_dir)
    if not quiet:
        m = r["metrics"]
        print(f"sca: {r['status']} · critical {m['critical']} · high {m['high']} · medium {m['medium']} · "
              f"low {m['low']} · unknown {m['unknown']} · suppressed {m['suppressed']} · "
              + " · ".join(f"{k} {v}" for k, v in r["scans"].items()))
        open_ = [f for f in r["findings"] if not f["suppressed"] and f["ecosystem"] != "npm-dev"]
        shown = r["blocking"] + [f for f in open_ if f not in r["blocking"]][:max(0, 15 - len(r["blocking"]))]
        for f in shown:
            tag = "BLOCKS" if f in r["blocking"] else "open"
            print(f"sca: {tag} {f['severity']} {f['ecosystem']} {f['package']} {f['version']} "
                  f"{f['id']} fixed in {f['fixed_in'] or 'no fix yet'}")
        if len(open_) > len(shown):
            print(f"sca: … {len(open_) - len(shown)} more open advisories in sca-report.html")
        if m["build_tools"]:
            print(f"sca: build tools (dev only, warn): {m['build_tools']} open, "
                  f"{m['build_tools_high']} critical or high; see sca-report.html")
        for e in expired:
            print(f"sca: suppression past review date, not applied: {e['ecosystem']} {e['package']} {e['id']}")
        if osv.failed:
            print(f"sca: OSV could not be read for {osv.failed} id(s): severity unknown")
    return r


def self_test() -> int:
    exp = json.loads((SELFTEST / "expected.json").read_text(encoding="utf-8"))
    on = dt.date.fromisoformat(exp["today"])
    stub = json.loads((SELFTEST / "osv.json").read_text(encoding="utf-8"))
    supp = (SELFTEST / "suppressions.json").read_text(encoding="utf-8")
    bad = []

    def online(vid):
        if vid in stub:
            return stub[vid]
        raise OSError("not found")

    def offline(vid):
        raise OSError("offline")

    tmp = Path(tempfile.mkdtemp(prefix="qa-sca-selftest-"))
    try:
        for i, c in enumerate(exp["cases"]):
            d = tmp / f"case{i}" / "scan"
            d.mkdir(parents=True)
            for scan, fname, empty in (("pip", "pip.json", {"dependencies": [], "fixes": []}),
                                       ("npm", "npm.json", {"vulnerabilities": {}, "metadata": {}}),
                                       ("npm_all", "npm-all.json", {"vulnerabilities": {}, "metadata": {}})):
                src = c.get(scan, "empty")
                if src == "empty":
                    (d / fname).write_text(json.dumps(empty), encoding="utf-8")
                elif src != "missing":
                    shutil.copy(SELFTEST / src, d / fname)
            shutil.copy(SELFTEST / "npm-lock.json", d / "npm-lock.json")
            if c.get("image"):
                shutil.copy(SELFTEST / c["image"], d / "trivy.json")
                if c.get("image_upstream"):
                    (d / "image.upstream").write_text("ghcr.io/example/app:latest\n", encoding="utf-8")
            else:
                (d / "image.skip").write_text("", encoding="utf-8")
            text = supp
            if c.get("suppressions") == "active only":
                text = json.dumps([e for e in json.loads(supp) if e["review_by"] >= exp["today"]])
            r = gate(d, tmp / f"case{i}" / "out", Osv(offline if c.get("osv") == "offline" else online),
                     on=on, qa_dir=tmp / f"case{i}" / "qa", quiet=True, supp_text=text)
            m = r["metrics"]
            wrong = [f"status {r['status']}"] if r["status"] != c["status"] else []
            wrong += [f"{k} {m[k]} (expected {c[k]})" for k in c
                      if k in m and m[k] != c[k]]
            doc = json.loads((tmp / f"case{i}" / "out" / "report.json").read_text(encoding="utf-8"))
            if any(f["package"] is None for f in doc["findings"]):
                wrong.append("a finding without a package")
            if wrong:
                bad.append(f"{c['name']}: " + ", ".join(wrong))
        # the suppression format accepts a distribution id (data-model.md "SCA suppression")
        applied, _ = load_suppressions(on, supp)
        if not any(e["id"].startswith("DSA-") for e in applied):
            bad.append("a DSA- suppression id was refused")
        # spec 002 behaviour unchanged: the deps checker still refuses npm entries
        try:
            deps_report.suppressions(today=on, text=supp)
            bad.append("deps_report.suppressions() accepted a non-pip entry (spec 002 changed)")
        except deps_report.Malformed:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for b in bad:
        print(f"scagate: self-test: FAILED: {b}")
    print(f"scagate: self-test: {'ok' if not bad else 'FAILED'} ({len(exp['cases'])} cases)")
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SCA gate (spec 003).")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--scan-dir")
    g.add_argument("--self-test", action="store_true")
    ap.add_argument("--out", default=str(Path(result.QA_DIR) / "sca"))
    a = ap.parse_args(argv)
    try:
        if a.self_test:
            return self_test()
        r = gate(Path(a.scan_dir), Path(a.out))
        return 1 if r["status"] == "fail" else 0
    except Bad as e:
        print(f"scagate: {e}", file=sys.stderr)
        return 2
    except result.ResultError as e:
        print(f"scagate: result: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
