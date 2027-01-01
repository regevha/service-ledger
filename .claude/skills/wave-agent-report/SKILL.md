---
name: wave-agent-report
description: Use when a lead builds a feature in waves with agents, at the end of every wave before the next one starts, and whenever the user says "wave agent report". Lists every agent that worked on the feature (the lead, planners, builders, testers and every reviewer run) with its model, exact model version and tokens consumed, the part it did and its PRs or commits.
---

# Wave agent report

The lead posts this report at the end of every wave, before the next wave starts. The user can also ask for one at any time by saying "wave agent report".

## Who is in it

Every agent that worked on the feature in that wave, not only the builders:

- the lead itself (first line);
- planning and design: `product-manager`, `architect`, `area-owner`, `ux-reviewer`;
- building: `db-engineer`, `backend-dev`, `frontend-dev`, `devops`, `chore`;
- testing: `tester`, `e2e-tester`;
- review: every `reviewer` and `reviewer-light` run, one line per run (a fix-round re-check is its own line);
- reporting: `project-manager`;
- any general agent standing in for a role (name the role it stood in for).

Agents that failed, were restarted or were stopped are listed too.

## What each line holds

- **Agent:** its role or agent name.
- **Model:** the model it ran on, as set when it started (`opus`, `sonnet`, `haiku`, or the model passed on the call).
- **Exact version:** the exact model version or ID, as recorded when the agent was started (see `docs/team/lead.md`, *Writing agent prompts*). Write `model not recorded` when there is no record. Never work a version out from the model name or from memory.
- **Tokens:** the tokens it consumed, as recorded from the usage figure its result reports (for example `subagent_tokens`), summed over its runs if it was resumed. Write `tokens not recorded` when no figure was shown, which is usually the case for the lead's own session. Never estimate.
- **Part:** what it did on the feature, with its task IDs.
- **Result:** its PRs or commits and their state (merged, open or dropped), or its verdict for a review. A failed, restarted or stopped agent says so here.

End with a total line: the number of agents; the tokens recorded, summed, with how many agents have `tokens not recorded`; and the count per model, with the exact versions under each (an agent with `model not recorded` still counts under its model).

## Format

```
Wave <N> agent report: <feature>
- <agent>, <model>, <exact version or "model not recorded">, <tokens or "tokens not recorded">: <part> (<task IDs>) -> <PRs or verdict, and state>
Total: <n> agents, <sum> tokens recorded (<k> not recorded); <model> <count> (<count> <exact version>, <count> model not recorded); <model> <count> (...)
```

Example (the version IDs and token counts are placeholders):

```
Wave 2 agent report: shared reading lists
- lead, opus, claude-opus-x-y, tokens not recorded: wave plan, merges (T224, T227) -> PR 209 merged, PR 212 open
- backend-dev, sonnet, claude-sonnet-x-y, 182,400 tokens: lists API (T224) -> PR 209 merged
- frontend-dev, sonnet, model not recorded, 151,000 tokens: shared lists page (T227) -> PR 212 open
- reviewer, opus, claude-opus-x-y, 96,300 tokens: review of T224 -> APPROVE on PR 209
- reviewer, opus, claude-opus-x-y, 88,700 tokens: review of T227 -> REQUEST CHANGES on PR 212
- e2e-tester, opus, claude-opus-x-y, 120,500 tokens: invite flow (T229), stopped and restarted -> commit abc1234 dropped
Total: 6 agents, 638,900 tokens recorded (1 not recorded); opus 4 (4 claude-opus-x-y); sonnet 2 (1 claude-sonnet-x-y, 1 model not recorded)
```

## Where it goes

Post it where the wave's progress is reported: in the lead's end-of-wave message to the user, and as its own comment on the `team-status` issue, right after the wave metrics comment (`docs/team/lead.md`, *Wave metrics*). Task IDs and short descriptions, roles, models, token counts, PR numbers, commit hashes and verdicts only; nothing from live runs or vendor data.

## Earlier waves

If the user asks for the report of an earlier wave in the middle of a build, rebuild it from the lead's notes, the session log and the PR and commit history. Mark every value that cannot be confirmed (`model not recorded`, `tokens not recorded`, `state not confirmed`) instead of filling it in.

## What stays out

No time or cost estimates, and no token estimates. Report only what was recorded or can be seen in GitHub.
