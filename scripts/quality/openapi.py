#!/usr/bin/env python3
"""Write the gateway's OpenAPI document and route inventory for DAST (spec 001, R7).

The app disables its OpenAPI endpoint (`openapi_url=None`), so DAST can't fetch a
spec from the running server. This script imports the app the way
scripts/route-matrix.py does, with a throw-away data directory, and writes:

- .qa/dast/openapi.json: `app.openapi()`, no server started, no code changed;
- .qa/dast/routes.json: every declared route from `authz.route_perms`, the
  SC-003 denominator, as {"http": [{method, path, kind, perms, scope}],
  "ws": [{path}], "roles": {role: [perm]}} (built-in roles, for the probes).

usage: openapi.py [--out DIR]
Exit: 0 written · 2 the gateway can't be imported (missing dependencies).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / ".qa" / "dast"))
    a = ap.parse_args(argv)
    # never the real data directory: importing the app must not touch an instance
    os.environ["WEBTERM_DATA_DIR"] = tempfile.mkdtemp(prefix="qa-openapi-")
    sys.path.insert(0, str(ROOT / "gateway"))
    warnings.simplefilter("ignore")  # third-party deprecation noise only; keep the log to counts
    try:
        from app import (api, authz, backup_api, deploy_keys_api, docker_api, files_api,
                         forward_api, hosts_api, mqtt_api, oidc_api, scim, services_api,
                         share_api, webauthn_api)
        from app.main import app
    except ImportError as e:
        print(f"openapi: cannot import the gateway ({e.name}). Install "
              "gateway/requirements.txt in this Python.", file=sys.stderr)
        return 2
    routers = [api.router, hosts_api.router, forward_api.router, backup_api.router,
               docker_api.router, services_api.router, deploy_keys_api.router, files_api.router,
               share_api.router, mqtt_api.router, webauthn_api.router, oidc_api.router, scim.router]
    rp = authz.route_perms(routers)
    http, ws = [], []
    for (method, path), (kind, spec) in sorted(rp.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if method == "WEBSOCKET" or path.startswith(("/ws/", "/agent/ws")):
            ws.append({"path": path, "kind": kind})
            continue
        if kind == "perm":
            http.append({"method": method, "path": path, "kind": "perm",
                         "perms": sorted(spec.perm), "scope": spec.kind or "",
                         "host_param": spec.host or ""})
        else:
            http.append({"method": method, "path": path, "kind": kind, "perms": [], "scope": ""})
    # WebSocket routes are not always in route_perms: add every declared one.
    seen = {w["path"] for w in ws}
    for r in app.routes:
        if type(r).__name__ == "APIWebSocketRoute" and r.path not in seen:
            ws.append({"path": r.path, "kind": "ws"})
            seen.add(r.path)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    spec = app.openapi()
    (out / "openapi.json").write_text(json.dumps(spec, indent=1, sort_keys=True), encoding="utf-8")
    roles = {k: sorted(v["perms"]) for k, v in authz.BUILTIN_ROLES.items()}
    (out / "routes.json").write_text(json.dumps({"http": http, "ws": ws, "roles": roles}, indent=1),
                                     encoding="utf-8")
    ops = sum(1 for p in spec.get("paths", {}).values() for m in p if m in
              ("get", "post", "put", "patch", "delete", "head", "options"))
    print(f"openapi: {ops} operations, {len(http)} HTTP routes, {len(ws)} WebSocket routes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
