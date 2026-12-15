#!/usr/bin/env python3
"""SAST leak check (spec 003, T013, FR-016, SC-008): CI outputs hold no line number or code.

Plants one shell-injection finding at a known line (4242) with a canary word in its code, in a
temp root. Runs sast.sh there with GITHUB_ACTIONS=true and a temp QA_DIR, then fails if any file
under that QA_DIR, or the console output, holds the line number or the canary. It also checks
the gate saw the planted finding (exit 1), so an empty scan cannot pass.

usage: sast_check.py
Exit: 0 no leak · 1 leak or the plant was not found · 2 sast.sh could not run.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LINE = 4242
CANARY = "sast_leak_canary_7f3a"


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="qa-sast-check-"))
    try:
        src = tmp / "root" / "gateway" / "app"
        src.mkdir(parents=True)
        body = "import subprocess\n" + "\n" * (LINE - 2)
        body += f"subprocess.run('echo ' + {CANARY}, shell=True)\n"
        (src / "plant.py").write_text(body, encoding="utf-8")
        qa = tmp / "qa"
        env = dict(os.environ, GITHUB_ACTIONS="true", QA_SAST_ROOT=str(tmp / "root"), QA_DIR=str(qa))
        env.pop("GITHUB_BASE_REF", None)
        p = subprocess.run(["sh", str(ROOT / "scripts/quality/sast.sh")], cwd=ROOT, env=env,
                           capture_output=True, text=True)
        if p.returncode == 2:
            print(f"sast_check: sast.sh could not run:\n{p.stderr}", file=sys.stderr)
            return 2
        leaks = []
        if p.returncode != 1:
            leaks.append(f"sast.sh exit {p.returncode}: the planted high finding was not reported")
        texts = {"console": p.stdout + p.stderr}
        for f in sorted(qa.rglob("*")):
            if f.is_file():
                texts[str(f.relative_to(qa))] = f.read_text(encoding="utf-8", errors="replace")
        if not any(k.startswith("sast") for k in texts) or "qa-result-sast.json" not in texts:
            leaks.append("no result or report written")
        if (qa / "sast" / "sast-report.html").exists() or (qa / "sast" / "findings.json").exists():
            leaks.append("a line-level file was written in CI mode")
        for name, text in texts.items():
            if CANARY in text:
                leaks.append(f"{name}: holds the planted code")
            if str(LINE) in text:
                leaks.append(f"{name}: holds the line number")
        for x in leaks:
            print(f"sast_check: LEAK: {x}")
        print(f"sast_check: {len(texts)} outputs checked, leaks={len(leaks)}")
        return 1 if leaks else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
