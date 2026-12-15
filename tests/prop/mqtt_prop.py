"""Property suite: MQTT payload validation (spec 001, T040, FR-014).

Entry points (existing, unchanged):
- `app.mqtthold.valid_mqtt_id`, `app.mqttlink.validate_username`, `validate_prefix`,
  `validate_ca`; documented refusal `mqttlink.LinkError` (status 400, `settings.mqtt*Invalid`).
- `tests/mqtt_contract.validate(topic, payload)`: the contract fixtures' validator for
  `docs/design/evershell-mqtt-v1.schema.json` (schema subset + semantic checks).
  It returns "" (accepted) or a reason; documents come from its own `snapshot` / `cond`
  builders, so a generated document is valid by construction.
"""
import json
import os
import re
import sys
import tempfile

os.environ.setdefault("WEBTERM_DATA_DIR", tempfile.mkdtemp())
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "..", "gateway"))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

from hypothesis import example, given, strategies as st  # noqa: E402

from _profiles import outcome, run_all  # noqa: E402
from app import mqtthold, mqttlink  # noqa: E402
import mqtt_contract as mc  # noqa: E402

TOPIC = "%s/%s/snapshot" % (mc.PREFIX, mc.SRC)
SUBJECT = {f: st.from_regex(p, fullmatch=True) for f, p in mc.SUBJECT.items()
           if f in ("host_offline", "health")}
KEYS = st.one_of(*[s.map(lambda x, f=f: "%s/%s" % (f, x)) for f, s in SUBJECT.items()])
DOCS = st.builds(
    lambda label, seq, keys, sev, muted: mc.snapshot(
        mc.inc_of(label), seq, conds=[mc.cond(k, severity=sev, muted=muted) for k in sorted(set(keys))]),
    st.text(max_size=20), st.integers(1, 10**9), st.lists(KEYS, max_size=6),
    st.sampled_from(["info", "warning", "critical"]), st.booleans())


@given(DOCS)
def prop_generated_valid_snapshots_are_accepted(doc):
    """A snapshot built by the contract builders is accepted by the fixtures' validator."""
    assert mc.validate(TOPIC, mc.canon(doc).decode()) == ""


@given(DOCS, st.sampled_from(["v", "src", "type", "rev", "families", "conditions", "ts"]),
       st.one_of(st.none(), st.integers(), st.text(max_size=8), st.lists(st.integers(), max_size=2)))
def prop_broken_snapshots_are_refused(doc, field, value):
    """Replacing a required field with a wrong-typed value is refused, never accepted."""
    if field != "v" and isinstance(value, type(doc.get(field))) and not isinstance(value, bool):
        return          # same type: may be valid (e.g. ts=0); only a type change must be refused
    if doc.get(field) == value:
        return
    doc = dict(doc, **{field: value})
    assert mc.validate(TOPIC, json.dumps(doc)) != ""


@given(st.text(max_size=200), st.text(max_size=400))
@example("evershell/abcdefghijklmnopqrstuvwxyz/events/x", "{}")
@example(TOPIC, "[" * 5000)
def prop_validator_never_raises(topic, payload):
    """Any topic and payload give "" or a reason string; the validator never raises."""
    assert isinstance(mc.validate(topic, payload), str)


@given(st.text(max_size=40))
def prop_valid_mqtt_id_is_exactly_26_base32(v):
    """`valid_mqtt_id` accepts exactly 26 characters of a-z and 2-7."""
    assert mqtthold.valid_mqtt_id(v) == bool(re.fullmatch(r"[a-z2-7]{26}", v))


@given(st.text(max_size=200))
@example("user\u0000")
@example("a" * 129)
def prop_username_refusal_is_documented(v):
    """`validate_username` returns the value or refuses with LinkError 400; no control characters pass."""
    kind, value = outcome(mqttlink.validate_username, (mqttlink.LinkError,), v)
    if kind == "ok":
        assert value == v and len(v) <= mqttlink.USERNAME_MAX
        assert not any(ord(c) < 32 or ord(c) == 127 for c in v)


@given(st.text(max_size=120))
@example("a/b/c/d")
@example("../x")
def prop_prefix_refusal_is_documented(v):
    """`validate_prefix` gives 1-3 segments of a-z 0-9 _ - or refuses with LinkError 400."""
    kind, value = outcome(mqttlink.validate_prefix, (mqttlink.LinkError,), v)
    if kind == "ok":
        assert re.fullmatch(r"[a-z0-9_-]{1,32}(/[a-z0-9_-]{1,32}){0,2}", value), value
    else:
        assert value.status == 400


PEMISH = st.builds(lambda pre, body, post: pre + "-----BEGIN CERTIFICATE-----\n" + body + "\n-----END CERTIFICATE-----\n" + post,
                   st.text(max_size=20), st.text(alphabet="ABCDEFabcdef0123456789+/=\n", max_size=400),
                   st.text(max_size=20))


@given(st.one_of(st.text(max_size=400), PEMISH))
def prop_ca_refusal_is_documented(pem):
    """`validate_ca` accepts '' or real certificates; anything else is LinkError 400, not a crash."""
    kind, value = outcome(mqttlink.validate_ca, (mqttlink.LinkError,), pem)
    if kind == "ok":
        assert value == "" or "BEGIN CERTIFICATE" in value
    else:
        assert value.status == 400


run_all(globals())
