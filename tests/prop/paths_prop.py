"""Property suite: path and file-name validation (spec 001, T037, FR-014, research R4).

Entry points (existing, unchanged): `app.fscopy.check_path`, `app.fserrors.show_path`.
Documented refusal: `fscopy.CopyRefused` with code `copy.badPath`.
"""
import os
import posixpath
import sys
import tempfile

os.environ.setdefault("WEBTERM_DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "gateway"))
sys.path.insert(0, os.path.dirname(__file__))

from hypothesis import example, given, strategies as st  # noqa: E402

from _profiles import outcome, run_all  # noqa: E402
from app import fscopy, fserrors  # noqa: E402

SEGMENT = st.one_of(st.sampled_from(["..", ".", "", "~", "etc", "a b", "x\x00y", "‮", "%2e%2e"]),
                    st.text(min_size=0, max_size=12))
PATHS = st.one_of(
    st.text(max_size=80),
    st.builds(lambda pre, segs: pre + "/".join(segs),
              st.sampled_from(["/", "~/", "~", "", "./", "../"]), st.lists(SEGMENT, max_size=8)),
)


@given(PATHS)
@example("/srv/../etc/passwd")
@example("~/..")
@example("/a/b/\x00")
def prop_accepted_paths_stay_inside_their_root(p):
    """An accepted path is absolute or ~-rooted, and normalising it never climbs above that root."""
    kind, value = outcome(fscopy.check_path, (fscopy.CopyRefused,), p)
    if kind == "refused":
        assert value.code == "copy.badPath", value.code
        return
    assert value == p
    assert p.startswith("/") or p == "~" or p.startswith("~/")
    rel = p[1:] if p.startswith("~") else p
    norm = posixpath.normpath(rel or "/")
    assert norm.startswith("/") and ".." not in norm.split("/"), norm
    assert "\x00" not in p and all(ord(c) >= 32 and ord(c) != 127 for c in p)


@given(st.lists(st.sampled_from(["a", "b", "..", "."]), min_size=1, max_size=6),
       st.sampled_from(["/", "~/"]), st.sampled_from(["", "\x00", "\n", "\x7f"]))
def prop_dotdot_and_control_variants_are_refused(segs, root, ctrl):
    """Any `..` segment or control character (NUL, newline, DEL) is refused."""
    p = root + "/".join(segs) + ctrl
    kind, _ = outcome(fscopy.check_path, (fscopy.CopyRefused,), p)
    if ".." in p.split("/") or ctrl:
        assert kind == "refused", p


@given(st.binary(max_size=2000))
@example(b"\xff\xfe\x00\x1b[31m\xe2\x80\xae")
def prop_show_path_never_raises(raw):
    """`show_path` accepts any bytes-decoded string and returns ≤ 300 printable-safe characters."""
    s = raw.decode("utf-8", "replace")
    out = fserrors.show_path(s)
    assert isinstance(out, str) and len(out) <= 300
    assert "\x00" not in out and "\x1b" not in out


@given(st.text(max_size=400))
def prop_show_path_on_any_text(s):
    """The same holds for any Unicode text, including format and bidi characters."""
    out = fserrors.show_path(s)
    assert isinstance(out, str) and len(out) <= 300
    assert "‮" not in out


run_all(globals())
