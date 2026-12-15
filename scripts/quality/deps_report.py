#!/usr/bin/env python3
"""Weekly dependency scan report (spec 002, FR-013 "Dependency scan", T021).

Reads the JSON outputs of the three scans in the weekly `deps` job:

    pip.json    pip-audit --format json   (QA Python pins)
    npm.json    npm audit --json          (pinned @vitest/coverage-v8)
    trivy.json  trivy image --format json (pinned ZAP image)

Writes .qa/deps/report.json (findings: ecosystem, package, version, severity,
fixed_in) and the result `deps`: fail on any critical or high finding, warn on
others or on a missing scan output, else pass. Package names and versions are
public; advisory text, URLs and paths are never copied.

The job's own exit rule stays with the scan steps; this script always exits 0
unless the result cannot be written (exit 2).

usage: deps_report.py [--dir .qa/deps]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import result  # noqa: E402

SEVERITIES = ("critical", "high", "medium", "low", "unknown")


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _s(v):
    return v if isinstance(v, str) and v.strip() else None


def _sev(v):
    v = (v or "").lower()
    return {"moderate": "medium"}.get(v, v) if v in SEVERITIES + ("moderate",) else "unknown"


def pip_findings(d):
    """pip-audit JSON: {dependencies: [{name, version, vulns: [{fix_versions}]}]} (or the old list)."""
    deps = d.get("dependencies") if isinstance(d, dict) else d
    out = []
    for dep in deps if isinstance(deps, list) else []:
        if not isinstance(dep, dict):
            continue
        for v in dep.get("vulns") or []:
            if isinstance(v, dict):
                fix = [x for x in v.get("fix_versions") or [] if isinstance(x, str)]
                # pip-audit rates nothing: severity stays "unknown"
                out.append({"ecosystem": "pip", "package": _s(dep.get("name")), "version": _s(dep.get("version")),
                            "severity": "unknown", "fixed_in": ", ".join(fix) or None})
    return out


def npm_findings(d):
    """npm audit --json (v7+): {vulnerabilities: {name: {severity, fixAvailable}}}."""
    vulns = d.get("vulnerabilities") if isinstance(d, dict) else None
    out = []
    for name, v in (vulns or {}).items() if isinstance(vulns, dict) else []:
        if not isinstance(v, dict):
            continue
        fix = v.get("fixAvailable")
        out.append({"ecosystem": "npm", "package": _s(name), "version": None, "severity": _sev(v.get("severity")),
                    "fixed_in": _s(fix.get("version")) if isinstance(fix, dict) else None})
    return out


def trivy_findings(d):
    """Trivy JSON: {Results: [{Vulnerabilities: [{PkgName, InstalledVersion, FixedVersion, Severity}]}]}."""
    out = []
    for r in (d.get("Results") or []) if isinstance(d, dict) else []:
        for v in (r.get("Vulnerabilities") or []) if isinstance(r, dict) else []:
            if isinstance(v, dict):
                out.append({"ecosystem": "image", "package": _s(v.get("PkgName")),
                            "version": _s(v.get("InstalledVersion")), "severity": _sev(v.get("Severity")),
                            "fixed_in": _s(v.get("FixedVersion"))})
    return out


SCANS = {"pip.json": pip_findings, "npm.json": npm_findings, "trivy.json": trivy_findings}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Weekly dependency scan report.")
    ap.add_argument("--dir", default=str(result.QA_DIR / "deps"))
    a = ap.parse_args(argv)
    d = Path(a.dir)
    findings, missing = [], 0
    for name, parse in SCANS.items():
        data = _load(d / name)
        if data is None:
            missing += 1
            continue
        findings += [f for f in parse(data) if f["package"]]
    findings.sort(key=lambda f: (SEVERITIES.index(f["severity"]), f["ecosystem"], f["package"]))
    counts = {s: sum(f["severity"] == s for f in findings) for s in SEVERITIES}
    d.mkdir(parents=True, exist_ok=True)
    (d / "report.json").write_text(json.dumps({"findings": findings}, indent=1) + "\n", encoding="utf-8")
    status = "fail" if counts["critical"] or counts["high"] else "warn" if findings or missing else "pass"
    headline = f"{counts['critical']} critical · {counts['high']} high · {len(findings)} total"
    try:
        result.write_result("deps", status, headline,
                            dict(counts, total=len(findings), scans_missing=missing), artifact="deps")
    except (ValueError, OSError) as e:
        print(f"deps_report: cannot write the result: {type(e).__name__}", file=sys.stderr)
        return 2
    print(f"deps_report: {len(findings)} finding(s) · {missing} scan output(s) missing · {status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
