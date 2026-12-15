"""Property suite: CSV host import and export (spec 001, T041, FR-014).

Entry points (existing, unchanged):
- export helpers `app.api._csv_cell`, `_csv_port`, `_csv_bool`; documented refusal
  `ApiError(400, "host.badPort")` from `_csv_port`;
- the import route `POST /api/hosts/import` through the in-process ASGI client, as
  tests/hosts_csv_test.py does. The browser parses the CSV; the route takes its rows.
  Any rows give 2xx or 4xx, never 5xx.
"""
import asyncio
import os
import re
import sys
import tempfile

os.environ["WEBTERM_DATA_DIR"] = os.environ.get("WEBTERM_DATA_DIR") or tempfile.mkdtemp()
os.environ["WEBTERM_SETUP_TOKEN"] = "test-setup"
os.environ["WEBTERM_PUBLIC_URL"] = "http://localhost:8000"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "gateway"))
sys.path.insert(0, os.path.dirname(__file__))

from hypothesis import assume, example, given, strategies as st  # noqa: E402

from _profiles import outcome, run_all  # noqa: E402
import httpx  # noqa: E402
from app import api, config, db, security  # noqa: E402
from app.errors import ApiError  # noqa: E402
from app.main import app  # noqa: E402

FORMULA = re.compile(r"^[=+\-@\t\r]")
COLUMNS = ["name", "connection_type", "hostname", "port", "username", "via_host", "folder", "tags",
           "note", "require_2fa", "credential_policy", "auth_method", "agent_note"]
LOOP = asyncio.new_event_loop()
CLIENT = None


async def _boot():
    config.ensure_dirs()
    security.init_crypto(config.load_secret())
    await db.connect()
    await api.init_setup_token()
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=30,
                          headers={"origin": os.environ["WEBTERM_PUBLIC_URL"]})
    r = await c.post("/api/setup", json={"email": "a@b.co", "password": "parolabuna1",
                                         "setup_token": "test-setup"})
    if r.status_code != 200:
        sys.exit(f"hosts_csv_prop: setup failed ({r.status_code})")
    return c


@given(st.one_of(st.none(), st.integers(), st.text(max_size=60)))
@example("=cmd|' /C calc'!A0")
@example("\t=1")
@example("-2+3")
def prop_csv_cell_neutralises_formula_prefixes(v):
    """Every exported cell that starts with = + - @ TAB or CR gets one leading quote."""
    out = api._csv_cell(v)
    raw = "" if v is None else str(v)
    if FORMULA.match(raw):
        assert out == "'" + raw
    else:
        assert out == raw


def non_ascii_digit(v) -> bool:
    """Known finding F-CSV-PORT (prop-findings.json): str.isdigit() accepts digits like '²' or '٣'
    that int() refuses, so `_csv_port` raises ValueError and the import route answers 500."""
    return any(c.isdigit() and not c.isascii() for c in str(v or ""))


@given(st.sampled_from(["²", "٣٤", "²2", "𝟚𝟚"]))
@example("²")
def prop_known_csv_port_non_ascii_digit(v):
    """Regression (FR-018): a non-ASCII digit in the port is refused with ApiError 400."""
    kind, value = outcome(api._csv_port, (ApiError,), v)
    assert kind == "ok" or value.status_code == 400


@given(st.one_of(st.text(max_size=12), st.integers(-10, 70000), st.none()))
@example(" 22 ")
def prop_csv_port_accepts_or_refuses(v):
    """`_csv_port` gives None, a port 1..65535, or ApiError 400; nothing else escapes."""
    assume(not non_ascii_digit(v))      # the known finding has its own property above
    kind, value = outcome(api._csv_port, (ApiError,), v)
    if kind == "ok":
        assert value is None or (isinstance(value, int) and 1 <= value <= 65535)
    else:
        assert value.status_code == 400


@given(st.one_of(st.text(max_size=12), st.integers(), st.none(), st.booleans()))
def prop_csv_bool_never_raises(v):
    """`_csv_bool` returns a bool for any cell value."""
    assert isinstance(api._csv_bool(v), bool)


ROW_VALUE = st.one_of(st.text(max_size=40), st.integers(-5, 70000), st.sampled_from(
    ["ssh", "telnet", "agent", "serial", "jump", "1", "true", "=1+1", "../x", "\x00", "a" * 300]))
ROWS = st.lists(st.dictionaries(st.sampled_from(COLUMNS + ["extra", ""]), ROW_VALUE, max_size=8), max_size=6)
BODIES = st.one_of(
    st.builds(lambda rows: {"rows": rows}, ROWS),
    st.builds(lambda rows, opts: {"rows": rows, "options": opts}, ROWS,
              st.dictionaries(st.sampled_from(["folder", "tags", "credential_policy", "enroll_ttl", "x"]),
                              ROW_VALUE, max_size=4)),
    st.one_of(st.none(), st.integers(), st.text(max_size=20), st.lists(st.integers(), max_size=3)),
)


def has_known_port_finding(body) -> bool:
    rows = body.get("rows") if isinstance(body, dict) else None
    return isinstance(rows, list) and any(isinstance(r, dict) and non_ascii_digit(r.get("port"))
                                          for r in rows)


@given(st.just({"rows": [{"name": "known-port", "connection_type": "ssh", "hostname": "h", "port": "²"}]}))
def prop_known_import_non_ascii_port(body):
    """Regression (FR-018): a non-ASCII digit port in an import row gives 4xx, not 500."""
    r = LOOP.run_until_complete(CLIENT.post("/api/hosts/import", json=body))
    assert r.status_code < 500, r.status_code


@given(BODIES)
@example({"rows": [{"name": "x", "connection_type": "jump", "via_host": "x"}]})
@example({"rows": [], "options": {"enroll_ttl": "abc"}})
def prop_import_route_never_answers_5xx(body):
    """Any JSON body to POST /api/hosts/import gives a 2xx or 4xx answer, never a 5xx."""
    assume(not has_known_port_finding(body))
    r = LOOP.run_until_complete(CLIENT.post("/api/hosts/import", json=body))
    assert r.status_code < 500, r.status_code


CLIENT = LOOP.run_until_complete(_boot())
run_all(globals())
