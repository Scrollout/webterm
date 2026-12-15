#!/usr/bin/env python3
"""Write one public-safe QA result (spec 001, contracts/qa-result.schema.json).

Every quality job writes exactly one `.qa/qa-result-<method>.json` through this
module. `sum.py` turns those files into the public summary table, so this is the
gate that keeps finding detail out of public logs (FR-013, FR-043):

- the schema is checked by hand (stdlib only, no `jsonschema` dependency);
- metric values must be numbers, and metric names short identifiers;
- the headline is short and refuses URLs, paths, table pipes and long tokens
  that look like secrets. Callers build it from a fixed template per method.

Library:  write_result(method, status, headline, metrics, baseline=None, ...)
CLI:      result.py <method> <status> <headline> [name=value ...]
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA_DIR = Path(os.environ.get("QA_DIR", ROOT / ".qa"))

# Order matters: sum.py renders rows in this order (contracts/summary.md).
METHODS = ("cov-py", "cov-web", "prop", "fuzz", "mut", "sast", "sca", "formal", "formal-deep",
           "dast", "sql", "sql-owners", "config", "deps", "gate")
STATUSES = ("pass", "fail", "warn", "skip")
FIELDS = {"v", "method", "status", "headline", "metrics", "baseline", "artifact",
          "sealed", "commit", "run", "seconds"}
REQUIRED = ("v", "method", "status", "headline", "commit", "run")
HEADLINE_MAX = 60

_SHA = re.compile(r"^[0-9a-f]{40}$")
_URI = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:\S+$")
_METRIC = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_ARTIFACT = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
# Stricter than the schema on purpose: these shapes never belong in a headline.
_HEADLINE_BAD = (
    (re.compile(r"[\x00-\x1f\x7f|`<>\[\]\\]"), "control, markup or table character"),
    (re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://"), "URL"),
    # a path has a slash and a letter in one word; "5/5" is a ratio, not a path
    (re.compile(r"\S*[A-Za-z~]\S*/\S*|\S*/\S*[A-Za-z]\S*"), "path"),
    (re.compile(r"[A-Za-z0-9+/_=-]{16,}"), "long token"),
    (re.compile(r"-{3,}|="), "key armour or assignment"),
    (re.compile(r"@"), "address"),
)


class ResultError(ValueError):
    """A result that would break the schema or leak detail."""


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate(obj) -> None:
    """Raise ResultError unless obj is a valid, public-safe qa-result v1."""
    if not isinstance(obj, dict):
        raise ResultError("result is not an object")
    extra = set(obj) - FIELDS
    if extra:
        raise ResultError(f"{len(extra)} unknown field(s)")
    for k in REQUIRED:
        if k not in obj:
            raise ResultError(f"missing field {k}")
    if obj["v"] != 1 or isinstance(obj["v"], bool):
        raise ResultError("v must be 1")
    if obj["method"] not in METHODS:
        raise ResultError("unknown method")
    if obj["status"] not in STATUSES:
        raise ResultError("unknown status")
    h = obj["headline"]
    if not isinstance(h, str) or not h.strip():
        raise ResultError("headline must be a non-empty string")
    if len(h) > HEADLINE_MAX:
        raise ResultError(f"headline longer than {HEADLINE_MAX}")
    for rx, what in _HEADLINE_BAD:
        if rx.search(h):
            raise ResultError(f"headline contains a {what}")
    m = obj.get("metrics", {})
    if not isinstance(m, dict):
        raise ResultError("metrics must be an object")
    for k, v in m.items():
        if not isinstance(k, str) or not _METRIC.match(k):
            raise ResultError("bad metric name")
        if not _is_number(v):
            raise ResultError("metric values must be numbers (FR-043)")
    b = obj.get("baseline")
    if b is not None and not _is_number(b):
        raise ResultError("baseline must be a number or null")
    a = obj.get("artifact")
    if a is not None and (not isinstance(a, str) or not _ARTIFACT.match(a)):
        raise ResultError("bad artifact name")
    if not isinstance(obj.get("sealed", False), bool):
        raise ResultError("sealed must be a boolean")
    if not isinstance(obj["commit"], str) or not _SHA.match(obj["commit"]):
        raise ResultError("commit must be a 40-char hex SHA")
    if not isinstance(obj["run"], str) or not _URI.match(obj["run"]) or len(obj["run"]) > 200:
        raise ResultError("run must be a URI")
    s = obj.get("seconds")
    if s is not None and (not _is_number(s) or s < 0):
        raise ResultError("seconds must be a number >= 0")


def _commit() -> str:
    sha = os.environ.get("GITHUB_SHA", "")
    if not _SHA.match(sha):
        try:
            sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                 text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            sha = "0" * 40
    return sha


def _run() -> str:
    server = os.environ.get("GITHUB_SERVER_URL")
    repo = os.environ.get("GITHUB_REPOSITORY")
    run_id = os.environ.get("GITHUB_RUN_ID")
    if server and repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return "urn:qa:local"


def _seconds():
    t0 = os.environ.get("QA_T0")
    try:
        return round(max(0.0, time.time() - float(t0)), 1) if t0 else None
    except ValueError:
        return None


def build(method, status, headline, metrics=None, baseline=None, artifact=None,
          sealed=False, seconds=None) -> dict:
    obj = {"v": 1, "method": method, "status": status, "headline": headline,
           "metrics": dict(metrics or {}), "baseline": baseline, "artifact": artifact,
           "sealed": bool(sealed), "commit": _commit(), "run": _run()}
    s = seconds if seconds is not None else _seconds()
    if s is not None:
        obj["seconds"] = s
    validate(obj)
    return obj


def write_result(method, status, headline, metrics=None, baseline=None, artifact=None,
                 sealed=False, seconds=None, out_dir=None) -> Path:
    """Validate and write .qa/qa-result-<method>.json. Raise ResultError if invalid."""
    obj = build(method, status, headline, metrics, baseline, artifact, sealed, seconds)
    d = Path(out_dir) if out_dir else QA_DIR
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"qa-result-{method}.json"
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def main(argv) -> int:
    if len(argv) < 3:
        print(__doc__.strip().splitlines()[0])
        print("usage: result.py <method> <status> <headline> [name=value ...]", file=sys.stderr)
        return 2
    metrics = {}
    for kv in argv[3:]:
        k, _, v = kv.partition("=")
        try:
            metrics[k] = float(v) if "." in v else int(v)
        except ValueError:
            print("result: metric values must be numbers", file=sys.stderr)
            return 1
    try:
        p = write_result(argv[0], argv[1], argv[2], metrics)
    except ResultError as e:
        print(f"result: refused: {e}", file=sys.stderr)
        return 1
    print(f"result: wrote {p.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
