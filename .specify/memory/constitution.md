<!--
Sync Impact Report (3.0.0 → 3.0.1, 2026-12-15)
- Principle IV, last bullet: reworded. "No CI job enforces it" is no longer true: spec 003 adds
  `task qa:sca` and makes the release gate fail on a critical or high advisory with a fix.
  (PATCH: wording only; the MUST is unchanged.)
- Templates and guidance: no change needed.

Sync Impact Report (2.0.0 → 3.0.0, 2026-12-15)
- Removed from Principle I: "Security issues are reported privately per SECURITY.md, never in a
  public issue or PR." (MAJOR: a principle rule is removed.)
- Why: the maintainer decided that QA security findings (DAST, SCA) are published as plain run
  artifacts and in the findings report of a public repository (specs 002 and 003).
- Templates: none reference the removed rule. Guidance: SECURITY.md stays as the channel for
  outside reporters; it no longer binds the project's own QA reports.
- Follow-up: specs/003-sast-sca Clarifications record SAST line detail as local-only by choice.
-->
# EverShell Constitution

EverShell (code name WebTerm) is a browser terminal whose sessions outlive the tab: a FastAPI
gateway, a React frontend and a signed, single-file host agent, shipped as one container image.
This document states the rules every change, spec, plan and task in this repository MUST follow.

## Core Principles

### I. Security First (NON-NEGOTIABLE)

EverShell holds shells, credentials and keys for other machines; a mistake grants access.

- Every route and WebSocket MUST declare its permission in `gateway/app/authz.py`; a route that
  does not is a failing test (`tests/route_auth_test.py`, `tests/rbac_matrix_test.py`).
- A denied request for something the caller may not see MUST look identical to "not found"
  (404 with no oracle), including before step-up.
- Secrets MUST NOT appear in URLs, logs, error messages, the audit log or `Config.Env`; secrets
  reach the gateway through `<NAME>_FILE` (Docker secrets) or an untracked `.env`.
- A fixed vulnerability MUST land with a regression test (`tests/sec_*`, `tests/pentest_*`).
- Changes to the trust model MUST update `docs/THREAT-MODEL.md` in the same change.

### II. Invariants Are Written Down and Enforced

Rules that contributors have broken before live in `docs/design/INVARIANTS.md` as `INV-NN`.

- Code that enforces an invariant MUST carry its `INV-NN` anchor comment, and the invariant MUST
  name at least one test; `tests/invariants_test.py` keeps the page, code and tests in step.
- A change that touches hosts, credentials, step-up, shares, roles, the command guardrail, the
  agent, forwards or encryption at rest MUST be checked against every relevant invariant.
- A new rule learned from an incident MUST be added as a new `INV-NN`, not buried in a comment.

### III. Every Change Is Tested; Releases Are Gated

- One change = one coherent PR with tests that fail without the change.
- `make test` and CI run the same list from `scripts/run-tests.sh`. A new Python test file MUST
  be registered in exactly one runner list: a group there (`ci`, `local`, `stack`, `root`), or,
  for property and fuzz suites in `tests/prop/`, `scripts/quality/prop.sh`. The `ci` group and
  the per-change `prop` profile MUST stay hermetic and deterministic: no real agent, tmux, sshd,
  browser or network, and a fixed seed.
- Behaviour visible in the browser MUST be covered by a Playwright flow in `scripts/e2e-*.mjs` or
  the smoke test; frontend logic MUST be covered by Vitest.
- A red gate MUST NOT be bypassed, skipped or retried into green without a written cause; flaky
  tests are fixed or quarantined with an issue, never silently retried.

### IV. Few, Pinned, Verified Dependencies

- Runtime dependencies MUST be pinned to exact versions; `gateway/requirements.lock` MUST carry
  hashes and stay in sync with `requirements.txt` (`scripts/check-reqs-lock.py`).
- Base images and third-party images MUST be pinned by digest; GitHub Actions by commit SHA.
- A new dependency MUST be justified in a comment beside its pin (what it replaces, why the
  standard library is not enough). Prefer the standard library.
- Known-vulnerable shipped dependencies MUST be fixed, or carry a written exception, before a
  release. `task qa:sca` checks the shipped lock files on every change and the product image on
  `main`, tags and weekly; the release gate fails on a critical or high advisory with a fix.

### V. The Agent Is a Separate, Signed Product

- `agent/ptyd.py` MUST remain one file, Python 3.6+ compatible and standard-library only.
- Any change to it MUST bump `AGENT_VERSION` and be re-signed (`scripts/sign-agent.py`); CI
  refuses an unsigned or mismatched agent.
- The gateway MUST NOT gain new powers on a host through an agent update (INV-09, INV-10): new
  agent operations are opt-in, bounded and documented.
- Older enrolled agents MUST keep working against a newer gateway, or be refused with a clear,
  versioned message.

### VI. Compatibility and Versioning

- The gateway follows semantic versioning (`GATEWAY_VERSION` in `gateway/app/config.py`); every
  release has a `CHANGELOG.md` section.
- Database changes MUST be additive entries appended to `MIGRATIONS` in `gateway/app/db.py`, run
  automatically on start; existing migrations are never edited. Schema snapshots in
  `tests/fixtures/db-schema/` MUST be updated deliberately.
- Published contracts (MQTT `v1` in `tests/fixtures/mqtt-v1/`, the REST API error codes in
  `gateway/app/errors.py`, the agent protocol) MUST NOT change incompatibly without a new
  version and a migration path.
- Upgrades MUST be reversible with `upgrade.sh` / `rollback.sh` and must not lose data.

### VII. One Design System, Two Languages, Accessible by Default

- UI MUST follow `docs/design/DESIGN-SYSTEM.md`: primitives from `frontend/src/components/ui/`,
  semantic colour tokens, the type scale and SVG icons from `Icons.tsx`; the design guard tests
  MUST pass.
- Product branding follows `docs/brand/cursor/README.md`: **EverShell** in prose,
  **evershell.dev** for the domain, the tagline exactly "Close the tab. Keep the shell."
- Every user-facing string MUST go through `t()` and exist in both `frontend/src/lang/en.ts`
  and `frontend/src/lang/ro.ts` with the same placeholders (`tests/i18n_catalog_test.py`).
- No new serious axe-core violation may ship; layouts MUST work on the audited mobile devices.

### VIII. Explain the Why

- Comments explain constraints, pitfalls and incidents, not the next line. New comments,
  commits, docs and user-facing text are in English; existing Romanian comments are kept, not
  churned.
- Documentation changes ship with the code they describe; counts and versions quoted in docs are
  checked by CI (`scripts/check-doc-counts.sh`).
- Every gateway module starts with a docstring stating what it owns.

## Twelve-Factor Practices

EverShell follows the twelve-factor methodology. Where the product's nature requires a deviation,
the deviation is stated here and is the only one allowed.

1. **Codebase.** One repository, one history, many deploys. The gateway, frontend, agent, site
   and deploy kit are versioned together; a release tag identifies all of them.
2. **Dependencies.** Every dependency is declared and pinned (Principle IV). Nothing relies on an
   undeclared system tool; required host tools (tmux, gosu) are installed by the Dockerfile or
   `install.sh`, which say so when one is missing.
3. **Config.** Deploy-specific configuration comes from the environment and is read only in
   `gateway/app/config.py` through `_str`, `_num` and `_secret` (which also reads `<NAME>_FILE`).
   Every variable is listed in `.env.example` / `.env.prod.example` and `docs/CONFIGURATION.md`,
   and passed by both compose files (`tests/compose_env_test.py`). Settings an administrator
   changes in the UI are application data in the database, not config. Code MUST NOT read
   `os.environ` outside `config.py`. Known exceptions still to move there: `fwddomain.py`
   (`WEBTERM_FORWARD_DOMAIN`), `netnames.py` (`WEBTERM_ALLOW_LOOPBACK_TARGETS`) and `api.py`
   (`WT_INSECURE`).
4. **Backing services.** SQLite, the MQTT broker, SMTP, the OIDC provider, Web Push and backup
   destinations (SFTP, FTPS, cloud) are attached resources, located and authenticated by config
   and replaceable without a code change.
5. **Build, release, run.** CI builds the image once, tests that exact image, signs it with
   cosign and publishes an immutable tag. Deploys pull a tag; they never build. The container
   root filesystem is read-only, so code cannot change at run time. Releases are never mutated;
   a fix is a new release.
6. **Processes.** The gateway keeps no state that must survive a restart outside the data volume
   (`WEBTERM_DATA_DIR`). *Deviation:* live terminal sessions are held in memory and SQLite is a
   single-writer store, so exactly one gateway instance serves a data volume; instance fencing
   (`tests/instance_fence_test.py`) enforces it. Anything that must outlive the process is
   written to the volume before acknowledgement or flushed on shutdown.
7. **Port binding.** The gateway is self-contained (uvicorn) and exports HTTP and WebSocket on
   port 8000; Caddy or Traefik terminate TLS in front of it.
8. **Concurrency.** Work is split by process type (gateway, edge-renderer, broker, reverse proxy,
   host timers). *Deviation:* per Factor 6, the gateway scales vertically, not by replicas;
   capacity is protected by resource caps (`mem_limit`, `pids_limit`), not by more instances.
9. **Disposability.** Start-up is fast and gated by `/healthz`; shutdown is graceful and flushes
   in-memory counters and recordings in the FastAPI lifespan; writes are crash-safe (SQLite WAL,
   atomic renames). Any container may be killed and restarted at any time.
10. **Dev/prod parity.** Development, CI and production run the same image, the same compose
    variable set and the same session backend (tmux), so tests exercise what ships.
11. **Logs.** Processes write an unbuffered event stream to stdout/stderr and never manage log
    files; rotation belongs to the runtime (Docker `json-file` limits). Logs MUST NOT contain
    secrets. The audit log is product data in the database, not a log stream.
12. **Admin processes.** One-off tasks (backup, restore, cert renewal, re-locking dependencies,
    signing the agent) are scripts in `scripts/` or root-level kit scripts, exposed as `Makefile`
    targets, versioned with the code and run against the same release. Developer quality tasks
    (`qa:*`: coverage, property tests, fuzzing, mutation, formal models, DAST) are exposed in
    `Taskfile.yml` instead; operator and admin tasks MUST stay `Makefile` targets. The scripts in
    `scripts/` stay canonical: CI calls them directly and MUST NOT depend on the task runner.
    Schema migrations run automatically at start-up, never by hand.

## A Home for Everything

Every kind of artifact has exactly one home. A new file goes in its kind's home; a kind of
artifact with no home listed here MUST get one by amendment before the first such file lands.

| Artifact | Home | Rule |
|---|---|---|
| Gateway code | `gateway/app/<concern>.py` | One module owns one concern and says so in its docstring. Routes live in `*_api.py` routers; `api.py` keeps tagged `# ── [tag] ──` sections and is imported only by `main.py` (`tests/import_layers_test.py`). |
| Host agent | `agent/ptyd.py` (+ `.sig`, `shell-integration.sh`) | Single file, stdlib only (Principle V). |
| Frontend components | `frontend/src/components/` | Shared primitives in `components/ui/`, settings tabs in `components/settings/`. |
| Frontend logic | `frontend/src/lib/<topic>.ts` | Non-visual logic is kept out of components so it can be unit-tested. |
| UI strings | `frontend/src/lang/{en,ro}.ts` | Never hard-coded in components. |
| Static web assets | `frontend/public/` (app), `site/` (evershell.dev) | Brand files come from `docs/brand/cursor/`. |
| Runtime configuration | `gateway/app/config.py` | The only reader of the environment; documented in `.env*.example` and `docs/CONFIGURATION.md`. |
| Secrets | Outside the repository | `/run/secrets` via `<NAME>_FILE`, or an untracked `.env`. gitleaks guards the tree. |
| Deployment configuration | `Dockerfile`, `docker-compose*.yml`, `Caddyfile`, `deploy/` | systemd units, broker and Authentik config under `deploy/<service>/`. |
| Database schema and migrations | `gateway/app/db.py` (`SCHEMA`, `MIGRATIONS`) | Append-only migrations, no ORM. |
| SQL queries | The module that owns the data | Parameterised (`?`) only. Never format values into SQL. Connection-type SQL lives only in `gateway/app/conntypes.py`. |
| Backend tests | `tests/<topic>_test.py` | Registered in a `scripts/run-tests.sh` group. Shared helpers are `tests/<name>.py` without `_test`. |
| Property and fuzz suites | `tests/prop/<topic>_prop.py` | Registered in `scripts/quality/prop.sh`. Reach targets only through existing interfaces. Minimal failing inputs stay as `@example` regression cases. |
| Formal models | `tests/formal/<protocol>/` | `<Protocol>.tla`, `MC.cfg` (must hold) and `Broken.cfg` (must be caught). The header names the design document, the `INV-NN` and the bounds. |
| Test fixtures and vectors | `tests/fixtures/<area>/` | Contract fixtures are versioned (`mqtt-v1`, `db-schema/vX.Y.Z.json`). Quality baselines, DAST suppressions and mutation equivalents live in `tests/fixtures/quality/` and change only by review. |
| Frontend tests | Next to the source as `*.test.ts(x)` | Run by Vitest. |
| Browser and end-to-end tests | `scripts/e2e-*.mjs`, `scripts/smoke-boot.mjs`, `scripts/mobile-audit.mjs`, `tests/ui_review.mjs` | Run by CI against the built image. |
| Tools and one-off scripts | `scripts/` | Entry points are `Makefile` targets. Root-level `install.sh`, `upgrade.sh`, `rollback.sh`, `remove.sh`, `deploy.sh`, `setup.sh` are the operator kit. |
| Quality tooling | `scripts/quality/` | Coverage, property, fuzz, mutation, formal, DAST and summary scripts, with their pinned `requirements.txt` (hashes). Never shipped in the image. |
| Developer task entry point | `Taskfile.yml` | `qa:*` tasks only; each task calls one `scripts/quality/` script. |
| CI pipelines | `.github/workflows/` | Workflows that run tests call `scripts/run-tests.sh` groups. Quality gates live in `qa.yml` (per change) and `qa-weekly.yml` (scheduled), named with short job ids. |
| Product and operator docs | `docs/` | One topic per file. |
| Design records and invariants | `docs/design/` | `INVARIANTS.md`, `DESIGN-SYSTEM.md`, `ARCHITECTURE.md`, feature designs. |
| Brand | `docs/brand/cursor/` | Logos, icons, `colors.css`. |
| Release history | `CHANGELOG.md` | One section per version. |
| Feature specs, plans, tasks | `specs/<NNN-feature>/` | Created by Spec Kit commands. |
| Spec Kit templates and memory | `.specify/templates/`, `.specify/memory/` | Edited through Spec Kit commands and amendments, not ad hoc. |

## Development Workflow and Quality Gates

- Work happens on a branch; `main` receives reviewed PRs only.
- Before a PR is opened, these MUST pass locally: `make test`, `npm run lint`, `npm test` and
  `npm run build` in `frontend/`.
- Quality gates (`qa` workflow): `cov-py` and `cov-web` (no drop over 0.5 points below the
  reviewed baseline), `prop`, `formal`, `sql` (SQL and configuration homes) and passive `dast`
  run on every PR; all but `dast` are required checks. The active `dast` scan runs on `main` and `v*` tags. A red `qa / gate` (open
  high or critical DAST finding, or an untriaged fuzz crash) blocks a release. Weekly `qa-weekly`
  results (fuzzing, mutation, deep model checks) open work; mutation drops do not block.
- Fuzz crashes and DAST finding details are security-sensitive: they go to private advisories or
  sealed artifacts, never to public logs, issues or plain artifacts.
- Every plan produced by `/speckit-plan` MUST pass a Constitution Check against this document;
  any deviation is recorded with its justification in the plan's Complexity Tracking table.

## Governance

- This constitution supersedes other practice documents. `AGENTS.md`, `CONTRIBUTING.md` and
  `docs/DEVELOPMENT.md` give day-to-day guidance and MUST NOT contradict it; when they do, this
  document wins and the other is corrected.
- Amendments are made by a PR that edits this file, includes a Sync Impact Report, updates any
  affected guidance document and is approved by a maintainer.
- Versioning: MAJOR for removing or redefining a principle or allowed deviation; MINOR for a new
  principle, section, factor rule or home; PATCH for clarifications and wording.
- Compliance: reviewers check every PR against the principles and the home table; spec, plan and
  task artifacts are checked by the Constitution Check gate. Unjustified complexity or a file
  outside its home is a blocking review comment.
- The constitution is reviewed at least once per MAJOR gateway release.

**Version**: 3.0.1 | **Ratified**: 2026-12-14 | **Last Amended**: 2026-12-15
