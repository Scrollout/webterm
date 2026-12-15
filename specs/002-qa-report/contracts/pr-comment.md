# Contract: PR report comment (`comment.md`)

Spec FR-006. Research R4.

## When

- Workflow `qa`, event `pull_request`, and `github.event.pull_request.head.repo.full_name == github.repository`.
- After the `report` job uploaded `qa-report` and its leak check passed.
- Never on forks, pushes, tags, manual or weekly runs.

## Job

- `report-comment`: `permissions: pull-requests: write` only. No checkout. One inline step:
  1. download `qa-report`;
  2. list the PR's issue comments; find the first whose body starts with `<!-- qa-report -->` and whose author is `github-actions[bot]`;
  3. `PATCH` it with `comment.md`, else `POST` a new comment.
- Logs print "comment created" or "comment updated" and the character count only.

## Body

```markdown
<!-- qa-report -->
# Quality report · <short sha> · <status>
<overview table>
<latest weekly run block>
<method sections as <details>, if they fit>
<debt counts>
Full report: artifact `qa-report` of run <run link>.
```

- At most 65 000 characters. If the full Markdown is longer, the body keeps the header, overview, weekly block and debt counts, then the last line. The cut never splits a table.
- Same allowlist as the report; it is built from the same report data.

## Failure

- The comment job fails on an API error. It changes no other job's status, and it is not a required check.
