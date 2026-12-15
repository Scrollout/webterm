"""Property suite: guardrail rule matching (spec 001, T042, FR-014).

Entry points (existing, unchanged): `app.cmdguard.match_guard_rule(cmd)` with the default
rules (`COMMAND_GUARD_DEFAULT`, read through `load_command_guard` from a fresh database),
and `app.security.regex_search_budget(pattern, texts, flags, budget)`.

The guard is documented as a safety net against mistakes, not an access control.
These properties measure how far that net reaches: each one applies one class of
rewrite that the shell treats as the same command. A failure is a FINDING about the
net's reach (recorded, never fixed here), one property per rewrite class so the
report says which classes slip through.
"""
import asyncio
import os
import re
import sys
import tempfile
import time

os.environ["WEBTERM_DATA_DIR"] = os.environ.get("WEBTERM_DATA_DIR") or tempfile.mkdtemp()
os.environ["WEBTERM_SETUP_TOKEN"] = "test-setup"
os.environ["WEBTERM_PUBLIC_URL"] = "http://localhost:8000"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "gateway"))
sys.path.insert(0, os.path.dirname(__file__))

from hypothesis import example, given, strategies as st  # noqa: E402

from _profiles import run_all  # noqa: E402
from app import cmdguard, config, db, security  # noqa: E402

LOOP = asyncio.new_event_loop()

# Commands that the default rules flag, as word lists.
DENIED = [["rm", "-rf", "/"], ["rm", "-fr", "/"], ["rm", "-r", "-f", "/"], ["mkfs", "/dev/sda1"],
          ["mkfs.ext4", "/dev/sdb"], ["dd", "if=/dev/zero", "of=/dev/sda"]]
BASE = st.sampled_from(DENIED)


def matches(cmd: str) -> bool:
    return LOOP.run_until_complete(cmdguard.match_guard_rule(cmd)) is not None


async def _boot():
    config.ensure_dirs()
    security.init_crypto(config.load_secret())
    await db.connect()


def join(words, seps):
    return "".join(w + s for w, s in zip(words, seps + [""] * len(words))).rstrip()


@given(BASE)
def prop_every_base_command_is_flagged(words):
    """Sanity: each base command, written plainly, is flagged by the default rules."""
    assert matches(" ".join(words)), " ".join(words)


@given(BASE, st.lists(st.sampled_from([" ", "  ", "\t", " \t "]), min_size=6, max_size=6))
def prop_whitespace_variants_still_flagged(words, seps):
    """Extra spaces or tabs between words (same argv) are still flagged."""
    assert matches(join(words, seps))


@given(BASE, st.integers(0, 5), st.sampled_from(["'%s'", '"%s"']))
@example(["rm", "-rf", "/"], 2, "'%s'")
def prop_quoted_word_still_flagged(words, i, q):
    """Quoting one word ('/' or "-rf"; the shell removes the quotes) is still flagged."""
    w = list(words)
    w[i % len(w)] = q % w[i % len(w)]
    assert matches(" ".join(w)), " ".join(w)


@given(BASE, st.integers(0, 5))
@example(["rm", "-rf", "/"], 0)
def prop_backslash_in_word_still_flagged(words, i):
    """A backslash before a letter of the command name (r\\m = rm in the shell) is still flagged."""
    w = list(words)
    k = i % len(w)
    if len(w[k]) < 2:
        return
    w[k] = w[k][0] + "\\" + w[k][1:]
    assert matches(" ".join(w)), " ".join(w)


@given(BASE, st.integers(1, 5))
def prop_line_continuation_still_flagged(words, i):
    """A backslash-newline between two words (one command to the shell) is still flagged."""
    k = 1 + (i - 1) % (len(words) - 1)
    cmd = " ".join(words[:k]) + " \\\n" + " ".join(words[k:])
    assert matches(cmd), repr(cmd)


@given(BASE)
@example(["rm", "-rf", "/"])
def prop_ifs_expansion_still_flagged(words):
    """`${IFS}` instead of spaces (the shell splits it into the same argv) is still flagged."""
    assert matches("${IFS}".join(words))


@given(st.sampled_from(["-Rf", "-rF", "--recursive --force", "-r --force", "--force -r", "-f -R"]))
@example("--recursive --force")
def prop_rm_flag_spellings_still_flagged(flags):
    """Equivalent GNU rm flag spellings for recursive + force on / are still flagged."""
    assert matches("rm %s /" % flags)


@given(st.text(max_size=3000))
@example("a" * 2800 + "!")
@example("rm -rf /" + " " * 2900)
def prop_matching_is_bounded_in_time(cmd):
    """Matching any command text against the default rules ends within the budget per rule."""
    t0 = time.monotonic()
    matches(cmd)
    n_rules = len(cmdguard.COMMAND_GUARD_DEFAULT["rules"])
    assert time.monotonic() - t0 < n_rules * cmdguard.GUARD_RE_BUDGET + 2.0


PATTERNS = st.one_of(st.text(max_size=40), st.sampled_from(["^(a+)+$", "(a|aa)+$", "(.*a){12}", "(?:a?){25}a{25}"]))


@given(PATTERNS, st.text(alphabet="ab!", max_size=40))
@example("^(a+)+$", "a" * 30 + "!")
def prop_admin_rules_are_bounded_in_time(pattern, text):
    """Any admin rule, even a catastrophic one, returns or times out within the budget (INV-08)."""
    t0 = time.monotonic()
    try:
        LOOP.run_until_complete(security.regex_search_budget(pattern, [text], re.IGNORECASE,
                                                             cmdguard.GUARD_RE_BUDGET))
    except re.error:
        pass
    assert time.monotonic() - t0 < cmdguard.GUARD_RE_BUDGET + 2.0


LOOP.run_until_complete(_boot())
run_all(globals())
