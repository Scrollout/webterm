# Repository settings for the QA checks (D2)

**Purpose**: maintainer steps that the QA workflows need and that code cannot do.
**Who**: an organization owner of `Scrollout`. Only organization owners may change the ruleset (FR-032, CICD-SEC-1).
**Created**: 2026-12-15 (T080).

## 1. Ruleset for `main` (FR-032, FR-053, FR-064)

Go to *Settings → Rules → Rulesets → New branch ruleset*.

- [ ] Name: `main protection`. Enforcement: **Active**.
- [ ] Target: the default branch (`main`).
- [ ] Bypass list: organization owners only. Add no app or team.
- [ ] Turn on **Require a pull request before merging**.
- [ ] Inside it, turn on **Require review from Code Owners** (FR-032, FR-033). `.github/CODEOWNERS` covers the QA paths.
- [ ] Turn on **Require status checks to pass**. Add these checks from the `qa` workflow.

GitHub lists each check by the job's display name, not by its job id:

| Job id | Check name to add |
|---|---|
| `cov-py` | Backend test coverage |
| `cov-web` | Frontend test coverage |
| `prop` | Property-based tests |
| `formal` | Formal model checks |
| `sql` | SQL placement and configuration home |

- [ ] Set the source of each check to **GitHub Actions**, so another app cannot report it.
- [ ] Do not add "Live app security scan" or "Summary": PR DAST is report only, and the summary always passes.
- [ ] Do not add "Release gate": it runs on `v*` tags only.
- [ ] Turn on **Block force pushes**.
- [ ] Save, then open a test PR and confirm the 5 checks show as "Required".

## 2. Secrets (FR-037, FR-038, FR-039)

Go to *Settings → Secrets and variables → Actions → New repository secret*.

### `QA_CORPUS_KEY`

Set on 2026-12-15 with `openssl rand -base64 32 | gh secret set QA_CORPUS_KEY`; the value was never printed or stored.

- [x] Run `openssl rand -base64 32` on a trusted machine.
- [x] Paste the output as the value of `QA_CORPUS_KEY`.
- [x] Clear the terminal. Do not save the value anywhere else.
- [ ] Add a calendar reminder to rotate it in 12 months.

### `QA_ADVISORY_TOKEN`

- [ ] Create a fine-grained personal access token (*Settings → Developer settings → Fine-grained tokens*).
  - Resource owner: `Scrollout`.
  - Repository access: **Only select repositories** → `Scrollout/webterm`.
  - Permissions: *Repository security advisories*: **Read and write**. No other permission. (*Metadata: read* is added by GitHub.)
  - Expiration: 90 days or less.
- [x] Paste the token as the value of `QA_ADVISORY_TOKEN` (set 2026-12-15).
- [ ] Name the maintainer who rotates it: ________ .
- [ ] Add a calendar reminder 7 days before it expires.

## 3. Labels

Go to *Issues → Labels → New label*. Both labels were created on 2026-12-15.

- [x] `qa:fuzz-triage`: "Fuzz crash, triage within 7 days". Colour: red.
- [x] `qa:mutation`: "Mutation score drop". Colour: yellow.

## 4. Confirm

- [ ] Run `qa-weekly` manually on `main` (*Actions → qa-weekly → Run workflow*).
- [ ] Confirm "Fuzz testing" seals the corpus and does not exit 2 for a missing key.
- [ ] Run `qa` manually on `main` with `depth=active` and `gate=true`.
- [ ] Confirm "Live app security scan" uploads a sealed report, and "Release gate" runs.
- [ ] Record the date and result in [run-log.md](run-log.md).

## Rotation

| Secret | When | After rotation |
|---|---|---|
| `QA_CORPUS_KEY` | every 12 months, or at once on a suspected leak | discard older sealed data; do not re-seal it |
| `QA_ADVISORY_TOKEN` | before it expires (≤ 90 days) | nothing else to change |
