#!/usr/bin/env python3
"""Table-ownership report (spec 001, T071, FR-054 to FR-056). Standard library + sqlglot.

usage: sqlowners.py --semgrep <out.json> [--propose]

Parses every `sql-text` site from sql.sh's Semgrep output with sqlglot (SQLite dialect),
splits writes (INSERT, UPDATE, DELETE, CREATE, DROP, ALTER target) from reads, and compares
each write with tests/fixtures/quality/sql-owners.json:
  foreign-write  the writing module is neither the table's owner nor a sharer with that op
  unowned        the table has no entry in the map (or a schema table is missing from it)
  unparsed       sqlglot could not parse the SQL text
Report only: result `sql-owners` is `warn` with any foreign write or unowned table, never
`fail` (FR-056). Exit 2 only on a malformed map or if fewer than 95% of texts parse (SC-012).
Writes .qa/sql/owners.json (artifact) and only counts to the log (FR-043).
--propose prints write counts per table and module, to draft or review the map.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import basefile  # noqa: E402
import result  # noqa: E402

ROOT = HERE.parent.parent
OWNERS = "tests/fixtures/quality/sql-owners.json"
OUT = result.QA_DIR / "sql"
OPS = ("insert", "update", "delete", "ddl")


class Bad(Exception):
    pass


def schema_tables() -> list:
    src = (ROOT / "gateway/app/db.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    texts = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in ("SCHEMA", "MIGRATIONS")
                                                for t in node.targets):
            for c in ast.walk(node.value):
                if isinstance(c, ast.Constant) and isinstance(c.value, str):
                    texts.append(c.value)
    return sorted({m for t in texts for m in re.findall(r"CREATE TABLE(?:\s+IF NOT EXISTS)?\s+(\w+)", t)})


def check_map(doc) -> dict:
    if not isinstance(doc, dict) or doc.get("v") != 1 or not isinstance(doc.get("tables"), dict):
        raise Bad("sql-owners.json: needs v 1 and a tables object")
    for t, e in doc["tables"].items():
        if not isinstance(e, dict) or not e.get("owner"):
            raise Bad(f"sql-owners.json: {t}: owner missing")
        for s in e.get("sharers", []):
            if not s.get("module"):
                raise Bad(f"sql-owners.json: {t}: a sharer has no module")
            ops = s.get("ops") or []
            if not ops or any(o not in OPS for o in ops):
                raise Bad(f"sql-owners.json: {t}: sharer {s['module']}: ops must be a non-empty subset of {OPS}")
            if len(str(s.get("reason", ""))) < 20:
                raise Bad(f"sql-owners.json: {t}: sharer {s['module']}: reason shorter than 20 chars")
    return doc["tables"]


def literal_text(src: str) -> str | None:
    """The string value of Python literal parts (adjacent parts joined, comments skipped);
    f-string fields become x. Falls back to the first quoted run for shell and TypeScript."""
    import io
    import tokenize
    parts, depth = [], 0
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src.strip()).readline):
            name = tokenize.tok_name[tok.type]
            if name == "STRING" and depth == 0:
                v = ast.literal_eval(tok.string)
                if not isinstance(v, str):
                    break
                parts.append(v)
            elif name == "FSTRING_START":
                depth += 1
            elif name == "FSTRING_MIDDLE" and depth == 1:
                parts.append(tok.string.replace("{{", "{").replace("}}", "}"))
            elif name == "FSTRING_END":
                depth -= 1
            elif depth and name == "OP" and tok.string == "{":
                parts.append("x")
            elif depth == 0 and name not in ("NL", "NEWLINE", "COMMENT", "INDENT", "DEDENT", "ENDMARKER"):
                break
    except (tokenize.TokenError, SyntaxError, ValueError):
        pass
    if parts:
        return "".join(parts)
    m = re.match(r"""^[^"'`]*(["'`])(.*?)\1""", src.strip(), re.S)    # shell / TypeScript text
    return m.group(2) if m else None


def module_of(path: str) -> str:
    return Path(path).stem if path.startswith("gateway/app/") else path


def analyse(text: str):
    """Return (writes [(table, op)], reads [table]) or None when unparsed."""
    import sqlglot
    from sqlglot import exp
    try:
        stmts = [s for s in sqlglot.parse(text, read="sqlite") if s is not None]
    except Exception:  # sqlglot raises several error types on bad input
        return None
    if not stmts:
        return None
    writes, reads = [], []
    for st in stmts:
        ctes = {c.alias_or_name for c in st.find_all(exp.CTE)}
        target = None
        if isinstance(st, exp.Insert):
            target, op = st.this.find(exp.Table) if st.this else None, "insert"
        elif isinstance(st, exp.Update):
            target, op = st.this if isinstance(st.this, exp.Table) else st.find(exp.Table), "update"
        elif isinstance(st, exp.Delete):
            target, op = st.this if isinstance(st.this, exp.Table) else st.find(exp.Table), "delete"
        elif isinstance(st, (exp.Create, exp.Drop, exp.Alter)):
            target, op = st.find(exp.Table), "ddl"
            if isinstance(st, exp.Create) and str(st.args.get("kind", "")).upper() in ("INDEX", "TRIGGER"):
                tbls = [t for t in st.find_all(exp.Table)]
                target = tbls[-1] if tbls else target
        if target is not None and target.name and target.name not in ctes:
            writes.append((target.name, op))
        for t in st.find_all(exp.Table):
            if t.name and t.name not in ctes and (target is None or t is not target):
                reads.append(t.name)
    return writes, reads


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Table-ownership report")
    ap.add_argument("--semgrep", required=True)
    ap.add_argument("--propose", action="store_true")
    a = ap.parse_args(argv)
    try:
        import logging
        import sqlglot  # noqa: F401
        logging.getLogger("sqlglot").setLevel(logging.ERROR)   # parse fallbacks are counted, not logged
    except ImportError:
        print("sqlowners: sqlglot is missing (pip install --require-hashes -r scripts/quality/requirements.txt)",
              file=sys.stderr)
        return 2
    tables = schema_tables()
    try:
        owners = {} if a.propose else check_map(json.loads(basefile.read(OWNERS, allow_missing=True)))
    except (Bad, basefile.BaseFileError, ValueError) as e:
        print(f"sqlowners: {e}", file=sys.stderr)
        return 2
    sg = json.loads(Path(a.semgrep).read_text(encoding="utf-8"))
    findings, texts, parsed = [], 0, 0
    counts = defaultdict(Counter)
    cache = {}
    texts_r = [r for r in sg.get("results", []) if r["check_id"].endswith("sql-text")]
    # Semgrep also reports the first part of an implicitly concatenated literal: keep the whole one
    spans = defaultdict(list)
    for r in texts_r:
        spans[r["path"]].append((r["start"]["offset"], r["end"]["offset"]))
    for r in texts_r:
        s0, e0 = r["start"]["offset"], r["end"]["offset"]
        if any(s <= s0 and e0 <= e and (s, e) != (s0, e0) for s, e in spans[r["path"]]):
            continue
        path = r["path"][2:] if r["path"].startswith("./") else r["path"]
        if path not in cache:
            cache[path] = (ROOT / path).read_bytes()
        src = cache[path][r["start"]["offset"]:r["end"]["offset"]].decode("utf-8", "replace")
        text = literal_text(src)
        texts += 1
        if text:
            text = text.replace("%s", "?")      # %-formatted placeholder lists
        res = analyse(text) if text else None
        mod, line = module_of(path), r["start"]["line"]
        if res is None:
            findings.append({"table": None, "module": mod, "op": None, "file": path, "line": line,
                             "kind": "unparsed"})
            continue
        parsed += 1
        writes, reads = res
        for t, op in writes:
            counts[t][(mod, op)] += 1
            e = owners.get(t)
            if a.propose:
                continue
            if e is None:
                findings.append({"table": t, "module": mod, "op": op, "file": path, "line": line,
                                 "kind": "unowned"})
            elif mod != e["owner"] and not any(s["module"] == mod and op in s["ops"]
                                                for s in e.get("sharers", [])):
                findings.append({"table": t, "module": mod, "op": op, "file": path, "line": line,
                                 "kind": "foreign-write"})
        for t in reads:
            if not a.propose and t not in owners and t in tables:
                findings.append({"table": t, "module": mod, "op": "read", "file": path, "line": line,
                                 "kind": "unowned"})
    if a.propose:
        for t in tables:
            c = counts.get(t, Counter())
            print(t, dict(c.most_common()))
        return 0
    for t in tables:
        if t not in owners:
            findings.append({"table": t, "module": None, "op": None, "file": "gateway/app/db.py", "line": None,
                             "kind": "unowned"})
    rate = parsed / texts if texts else 1.0
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "owners.json").write_text(json.dumps(findings, indent=0), encoding="utf-8")
    k = Counter(f["kind"] for f in findings)
    unowned_tables = len({f["table"] for f in findings if f["kind"] == "unowned"})
    owned = sum(1 for t in tables if t in owners)
    print(f"sqlowners: tables {len(tables)} · owned {owned} · unowned {unowned_tables} · "
          f"foreign writes {k['foreign-write']} · unparsed {k['unparsed']} of {texts} ({100 * rate:.1f}% parsed)")
    status = "warn" if k["foreign-write"] or unowned_tables else "pass"
    result.write_result("sql-owners", status,
                        f"{k['foreign-write']} foreign writes · {unowned_tables} unowned tables",
                        {"tables": len(tables), "owned": owned, "unowned": unowned_tables,
                         "foreign_writes": k["foreign-write"], "unparsed": k["unparsed"]},
                        artifact="sql")
    print(f"sqlowners: {status}")
    if rate < 0.95:
        print("sqlowners: fewer than 95% of SQL texts parse (SC-012)", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
