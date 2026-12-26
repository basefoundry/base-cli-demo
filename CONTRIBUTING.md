# Contributing to base-cli-demo

Thank you for improving this project.

## Workflow

1. Create or choose a GitHub issue before starting implementation work.
2. Use exactly one standard issue category label: `bug`, `enhancement`,
   `documentation`, `ci`, or `security`.
3. Create an issue-backed branch:

   ```text
   <category>/<issue>-<YYYYMMDD>-<slug>
   ```

   The category prefix must match the issue's single standard category label.
   This branch shape is tool-independent; `feat/`, `agent/`, `codex/`, and
   bare issue-number prefixes are invalid.

4. Use a dedicated Git worktree for each pull request so the main checkout can
   stay on the default branch:

   ```bash
   git fetch origin
   git worktree add -b <branch> ../base-cli-demo-worktrees/<slug> origin/<default-branch>
   ```

5. Keep the pull request scoped to the issue and link it with
   `Fixes #<issue>` or `Closes #<issue>` when merge should close the issue.
6. Run the project checks before opening or updating a pull request.
7. Update `CHANGELOG.md` only for notable user-visible or release-worthy
   changes.
8. After merge, sync the default branch, remove the worktree, and delete merged
   local and remote branches when safe:

   ```bash
   git pull --ff-only origin <default-branch>
   git worktree remove ../base-cli-demo-worktrees/<slug>
   git branch -d <branch>
   git push origin --delete <branch>
   ```

Useful commands:

```bash
basectl check base-cli-demo
basectl doctor base-cli-demo
basectl test base-cli-demo
```

## Project Intake recovery

Project Intake retries transient GitHub API pressure at most three times per
operation within one shared 180-second retry window. It respects `Retry-After`
and rate-reset timing, using the REST rate-limit read when GraphQL reports an
exhausted quota without headers. A reset beyond the remaining window stops the
run and prints a replay command instead of retrying early. Authentication and
nontransient permission errors fail without retrying.

After the reported reset, rerun synchronization for the affected issue:

```bash
gh workflow run project-intake.yml --repo basefoundry/base-cli-demo -f issue_number=<number>
```

Replaying a partial run reuses the existing Project item, fills only missing
planning fields and preserves an active open issue's Status. Closed issues map
to Done; reopened issues with Done return to the existing Backlog default.
Read back the issue's Project membership and fields after the run succeeds.
Offline regression coverage is in `tests/test_project_intake.py` and runs in
the normal consumer validation suite. No governance profile or Project schema
migration is involved.

Intake reads the exact Project item returned by `item-add`, rather than scanning
all Project items. It checks the item and Project identities and refuses an
incomplete field readback before changing any fields. A rate-limited attempt
still follows the bounded retry and manual replay procedure above.
