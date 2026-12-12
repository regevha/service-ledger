## Task
Closes #<task issue> · Task ID: T__ · Owner: <agent> · Mode: <team | direct>

<!-- Hand-off note: the four sections below (What changed, Unverified, Open requests, For the next agent)
are required on every task PR; CI (scripts/ci/check_handoff.py) fails a task PR whose description lacks a heading
or leaves it empty. Write "None" where there is nothing to say. Housekeeping branches (spec-, team-, team-sync-,
process-, closeout-, docs-) are exempt. -->

## What changed
<!-- Short summary. Stay inside the task's Files touched. -->

## Unverified
<!-- Every acceptance criterion or claim you could not run or observe, and why (e.g. needs Docker). "None" if all were run. -->

## Open requests
<!-- One issue link per request to another agent or area (#123), labelled task / deferred / needs-decision. "None" if there are none. -->

## For the next agent
<!-- What the next agent must know: interfaces, decisions, traps, where things are. -->

## Checks run
- [ ] Tests / lint / typecheck run and observed passing (list commands)
- [ ] Migration up/down/up and `alembic heads` shows one head (if schema changed)
- [ ] Browser smoke test (only if the task spec has `ui: true`)
- [ ] Only files listed in the task's `Files touched` changed
- [ ] Hand-off note file written: `docs/tasks/Tnn.md` (the long form; the sections above are the short form for the PR)

## Report block
```
Task:
Status: in-review
Changed files:
Interface provided:
Blockers:
Requests:
Open questions:
Hand-off: (the four sections above)
```
