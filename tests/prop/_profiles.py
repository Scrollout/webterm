"""Shared harness for the property suites in tests/prop/ (spec 001, T036, FR-014 to FR-018).

Suites are plain scripts: `python tests/prop/<topic>_prop.py`. Each defines `prop_*`
functions decorated with `@given` and ends with `run_all(globals())`.

Profiles, chosen by QA_PROFILE (data-model.md Property target):
- `ci`   (default): derandomize=True, max_examples=500, no deadline, no example database.
         The same commit gives the same cases and the same result.
- `fuzz`: random seed, very many examples, no deadline, the example database in
         .qa/fuzz/db (the sealed corpus). fuzz.sh repeats a suite until its time box ends.

These suites test the product; they never change it. A property that fails is a
FINDING, not a crash of the harness:
- the console shows only the property name, the exception type and the case count;
- the falsifying input goes to the private report .qa/prop/<suite>.json
  (and to the console only when QA_SHOW_INPUT=1, the local default outside CI);
- scripts/quality/prop.sh compares findings with tests/fixtures/quality/prop-findings.json.

Allowed outcomes (FR-017): `outcome(fn, refusals)` calls a handler and accepts a return,
or a refusal with one of the handler's documented error types. Anything else is re-raised
and becomes a finding.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

import contextlib
import io

from hypothesis import HealthCheck, Phase, Verbosity, settings
from hypothesis.database import DirectoryBasedExampleDatabase

ROOT = Path(__file__).resolve().parents[2]
PROFILE = os.environ.get("QA_PROFILE", "ci")
OUT = Path(os.environ.get("QA_PROP_OUT", ROOT / ".qa" / "prop"))
IN_CI = os.environ.get("CI") == "true"
SHOW_INPUT = os.environ.get("QA_SHOW_INPUT", "0" if IN_CI else "1") == "1"

_SUPPRESS = [HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much]
settings.register_profile(
    "ci", derandomize=True, max_examples=500, deadline=None, database=None,
    suppress_health_check=_SUPPRESS, verbosity=Verbosity.normal, print_blob=False)
settings.register_profile(
    "fuzz", derandomize=False, max_examples=int(os.environ.get("QA_FUZZ_EXAMPLES", "100000")),
    deadline=None, suppress_health_check=_SUPPRESS, verbosity=Verbosity.normal, print_blob=True,
    database=DirectoryBasedExampleDatabase(str(ROOT / ".qa" / "fuzz" / "db")),
    phases=[Phase.explicit, Phase.reuse, Phase.generate, Phase.target, Phase.shrink])
if PROFILE not in ("ci", "fuzz"):
    sys.exit(f"QA_PROFILE must be ci or fuzz, got {PROFILE!r}")
settings.load_profile(PROFILE)
SEED = None
if PROFILE == "fuzz":
    # One random seed per run, recorded in the report so a crash can be replayed (FR-017).
    # It seeds Hypothesis's per-thread generator, not `global_force_seed`: a forced seed
    # turns the example database (the corpus) off.
    import random as _random
    import hypothesis.core as _core
    SEED = int(os.environ.get("QA_FUZZ_SEED") or int.from_bytes(os.urandom(4), "big"))
    _core.threadlocal._hypothesis_global_random = _random.Random(SEED)


class Refused(Exception):
    """Raised by a suite's adapter when a handler refuses in its documented way."""


def outcome(fn, refusals=(), *args, **kwargs):
    """('ok', value) or ('refused', exception) for a documented refusal type (FR-017).

    Any other exception propagates: the property fails and Hypothesis shrinks the input.
    """
    try:
        return "ok", fn(*args, **kwargs)
    except tuple(refusals) as e:  # noqa: B030 — the tuple is the documented contract
        return "refused", e


def _counted(fn):
    """Wrap the inner test so the harness can count the cases Hypothesis ran."""
    box = {"n": 0}
    inner = fn.hypothesis.inner_test

    def counting(*a, **k):
        box["n"] += 1
        return inner(*a, **k)

    fn.hypothesis.inner_test = counting
    return box


def run_all(namespace: dict) -> None:
    """Run every `prop_*` function in `namespace`; write the report; exit 0 always.

    The exit code is 0 even with findings: the gate (prop.sh) decides with the baseline.
    A suite that cannot run (import error, harness error) exits 2 before this point.
    """
    suite = Path(namespace.get("__file__", "suite")).stem
    props = sorted((k, v) for k, v in namespace.items()
                   if k.startswith("prop_") and callable(v) and hasattr(v, "hypothesis"))
    if not props:
        print(f"{suite}: no prop_* functions with @given", file=sys.stderr)
        sys.exit(2)
    results = []
    for name, fn in props:
        box = _counted(fn)
        t0 = time.monotonic()
        rec = {"suite": suite, "property": name, "rule": (fn.__doc__ or "").strip().split("\n")[0]}
        # Hypothesis prints the falsifying example; product code may log. Both are private:
        # captured into the report, never echoed in CI (FR-043).
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                fn()
            rec.update(status="pass")
        except Exception as e:  # a failed property: a finding about the product
            notes = [n for n in getattr(e, "__notes__", []) if n]
            text = buf.getvalue()
            shown = [ln for ln in text.splitlines() if ln.startswith(("Falsifying", "  ", "    ", "Trying example"))]
            rec.update(status="finding", exception=type(e).__name__,
                       message=str(e)[:500],
                       input=("\n".join(notes + ["--- output ---"] + shown[-60:]))[:6000],
                       where="".join(traceback.format_exception(type(e), e, e.__traceback__, limit=-3))[-2000:])
        rec.update(cases=box["n"], seconds=round(time.monotonic() - t0, 2))
        results.append(rec)
        line = f"{suite}.{name}: {rec['status']} · {rec['cases']} cases"
        if rec["status"] == "finding":
            line += f" · {rec['exception']}"
        print(line, flush=True)
        if rec["status"] == "finding" and SHOW_INPUT:
            print("    " + rec["input"].replace("\n", "\n    "), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"suite": suite, "profile": PROFILE, "seed": SEED, "properties": results}
    (OUT / f"{suite}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    sys.stdout.flush()
    sys.stderr.flush()
    # hard exit: a suite may leave non-daemon threads (database, worker pools) behind
    os._exit(0)
