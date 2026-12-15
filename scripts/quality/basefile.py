#!/usr/bin/env python3
"""Print a QA baseline from the base branch (spec 001, FR-034).

A pull request must not loosen its own gate. On a pull request
($GITHUB_BASE_REF is set), the file comes from origin/$GITHUB_BASE_REF.
Everywhere else (push to main, tags, local runs), it comes from the working tree.

Only files under tests/fixtures/quality/ are served.

usage: basefile.py [--allow-missing] <tests/fixtures/quality/NAME.json>

--allow-missing: the base branch does not have the file yet (the first PR that
adds it). The working-tree copy is used, and a warning is printed.

Exit codes: 0 printed · 1 missing on the base branch · 2 bad path or no git ref.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWED = re.compile(r"^tests/fixtures/quality/[A-Za-z0-9_./-]+\.json$")


class BaseFileError(Exception):
    def __init__(self, msg, code):
        super().__init__(msg)
        self.code = code


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def read(path: str, allow_missing: bool = False) -> str:
    """Return the baseline text the gate must use. Raise BaseFileError."""
    path = path[2:] if path.startswith("./") else path
    if not ALLOWED.match(path) or ".." in path.split("/"):
        raise BaseFileError("only tests/fixtures/quality/*.json files are served", 2)
    base = os.environ.get("GITHUB_BASE_REF", "").strip()
    if not base:
        try:
            return (ROOT / path).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise BaseFileError(f"{path} does not exist", 1) from None
    if not re.match(r"^[A-Za-z0-9._/-]+$", base):
        raise BaseFileError("GITHUB_BASE_REF has unexpected characters", 2)
    ref = f"origin/{base}"
    if _git("rev-parse", "--verify", "--quiet", ref).returncode != 0:
        # actions/checkout fetches only the PR head; fetch the base tip too.
        f = _git("fetch", "--no-tags", "--depth=1", "origin",
                 f"+refs/heads/{base}:refs/remotes/origin/{base}")
        if f.returncode != 0:
            raise BaseFileError(f"cannot fetch {ref}", 2)
    r = _git("show", f"{ref}:{path}")
    if r.returncode == 0:
        return r.stdout
    if not allow_missing:
        raise BaseFileError(f"{path} is missing on {ref}; a gate never reads it from the PR head", 1)
    print(f"basefile: warning: {path} is missing on {ref}; using the PR copy "
          "(--allow-missing, first PR only)", file=sys.stderr)
    try:
        return (ROOT / path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise BaseFileError(f"{path} does not exist", 1) from None


def main(argv) -> int:
    allow = "--allow-missing" in argv
    args = [a for a in argv if a != "--allow-missing"]
    if len(args) != 1:
        print("usage: basefile.py [--allow-missing] <tests/fixtures/quality/NAME.json>", file=sys.stderr)
        return 2
    try:
        sys.stdout.write(read(args[0], allow))
    except BaseFileError as e:
        print(f"basefile: {e}", file=sys.stderr)
        return e.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
