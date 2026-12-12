#!/usr/bin/env python3
"""Fail a task PR whose description has no hand-off note.

A task PR (branch starts with a task ID, as classified by check_task_scope.py) must carry these
sections in its description, each as a Markdown heading (level 1-3) with real content under it:
  What changed | Unverified | Open requests | For the next agent
Template: .github/pull_request_template.md. HTML comments (the template's hints) do not count as
content; headings inside code fences are ignored. Write "None" where there is nothing to say.
"Open requests" must be "None" or point at issues (#123 or an /issues/123 link): a request that
is only prose is not tracked.

Housekeeping branches (spec-, team-, team-sync-, process-, closeout-, docs- plus a task ID) and
prefixes in docs/team/branch_exemptions on the BASE ref are exempt, exactly as in the task-scope
check, whose classify_branch and load_exemptions this script reuses. An invalid branch name fails
here too (the task-scope job explains the accepted forms).

Usage: PR_BODY=<description> check_handoff.py <branch> <base-ref>
       check_handoff.py <branch> <base-ref> --body-file <file>
       check_handoff.py --self-test
The description is passed in an environment variable or a file, never interpolated into a shell command.
"""
import os
import re
import sys

import check_task_scope as scope

REQUIRED = ("What changed", "Unverified", "Open requests", "For the next agent")
REQUIRED_LOWER = tuple(n.lower() for n in REQUIRED)
HEADING = re.compile(r"^(#{1,3})\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
NONE = re.compile(r"^\W*none\W*$", re.IGNORECASE)
ISSUE_REF = re.compile(r"(?:^|[^\w&])#\d+\b|/issues/\d+")


def sections(body: str) -> dict[str, str]:
    """Map normalised heading -> content (HTML comments removed, stripped) for the first heading of each name."""
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    found: dict[str, list[str]] = {}
    current: tuple[str, int] | None = None
    in_fence = False
    for line in body.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
        m = None if in_fence else HEADING.match(line)
        if m:
            level, name = len(m.group(1)), m.group(2).strip().lower()
            if current is None or level <= current[1] or name in REQUIRED_LOWER:
                # a required heading, or a same-or-higher one, closes the current section;
                # any other deeper heading stays part of its content
                current = (name, level) if name not in found else (None, level)  # first occurrence wins
                if name not in found:
                    found[name] = []
                continue
        if current and current[0]:
            found[current[0]].append(line)
    return {k: "\n".join(v).strip() for k, v in found.items()}


def problems(body: str) -> list[str]:
    secs = sections(body)
    out = []
    for name in REQUIRED:
        text = secs.get(name.lower())
        if text is None:
            out.append(f"missing section '{name}'")
        elif not text:
            out.append(f"section '{name}' is empty (write what applies, or 'None')")
        elif name == "Open requests" and not NONE.match(text) and not ISSUE_REF.search(text):
            out.append("section 'Open requests' must be 'None' or list issue links (#123)")
    return out


def check(cond: bool, what: str) -> None:
    if not cond:
        print(f"self-test FAILED: {what}")
        raise SystemExit(1)


GOOD = """## Task
Closes #5

## What changed
Added the thing.

## Unverified
None

## Open requests
- devops: add cache (#12)

## For the next agent
Use `foo()`.

## Report block
```
Task:
```
"""


def self_test() -> int:
    check(problems(GOOD) == [], "complete description passes")
    check(problems(GOOD.replace("\n", "\r\n")) == [], "CRLF line endings pass")
    check(problems("") == [f"missing section '{n}'" for n in REQUIRED], "empty body lists all four")
    no_head = GOOD.replace("## For the next agent\nUse `foo()`.\n", "")
    check(problems(no_head) == ["missing section 'For the next agent'"], "missing heading named")
    check(problems(GOOD.replace("Added the thing.", "")) == ["section 'What changed' is empty (write what applies, or 'None')"],
          "empty section fails")
    only_comment = GOOD.replace("Added the thing.", "<!-- Short summary. -->")
    check(len(problems(only_comment)) == 1, "template hint alone is not content")
    check(problems(GOOD.replace("- devops: add cache (#12)", "None.")) == [], "'None.' accepted for open requests")
    check(len(problems(GOOD.replace("- devops: add cache (#12)", "- devops: add cache"))) == 1,
          "request without an issue link fails")
    check(problems(GOOD.replace("(#12)", "(https://github.com/o/r/issues/12)")) == [], "issue URL accepted")
    check(len(problems(GOOD.replace("(#12)", "(PR#12x)"))) == 1, "not an issue reference")
    check(problems(GOOD.replace("## Unverified", "### unverified")) == [], "heading level 3, any case")
    check(len(problems(GOOD.replace("## Unverified\nNone\n\n", ""))) == 1, "unverified heading absent fails")
    # headings inside a code fence do not count
    fenced = "```\n" + GOOD.replace("```", "'''") + "\n```\n"
    check(len(problems(fenced)) == 4, "headings in a code fence are ignored")
    # a deeper heading belongs to its section's content
    deep = GOOD.replace("Added the thing.", "### Details\nAdded the thing.")
    check(problems(deep) == [], "sub-heading stays inside the section")
    # the untouched template fails: all four are comments only
    here = os.path.dirname(os.path.abspath(__file__))
    tpl = os.path.join(here, "..", "..", ".github", "pull_request_template.md")
    if os.path.exists(tpl):
        with open(tpl, encoding="utf-8") as f:
            check(len(problems(f.read())) == 4, "the untouched PR template fails all four sections")
    # branch kinds
    check(scope.classify_branch("T07-x")[0] == "task", "task branch is checked")
    check(scope.classify_branch("team-T215-x")[0] == "housekeeping", "housekeeping branch is exempt")
    print("self-test ok")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if args == ["--self-test"]:
        return self_test()
    body_file = None
    if "--body-file" in args:
        i = args.index("--body-file")
        if i + 1 >= len(args):
            print("Usage: --body-file needs a path")
            return 2
        body_file = args[i + 1]
        args = args[:i] + args[i + 2:]
    if len(args) != 2:
        print("Usage: PR_BODY=<text> check_handoff.py <branch> <base-ref> [--body-file F] | --self-test")
        return 2
    branch, base = args
    try:
        exempt = scope.load_exemptions(base)
    except RuntimeError as e:
        print(f"FAIL: {e}")
        return 1
    kind, task = scope.classify_branch(branch, exempt)
    if kind in ("housekeeping", "exempt"):
        print(f"Branch '{branch}' is a {kind} branch; no hand-off note required.")
        return 0
    if kind == "invalid":
        print(f"FAIL: branch '{branch}' carries no task ID, so it cannot be classified (see the task-scope check).")
        return 1
    if body_file:
        with open(body_file, encoding="utf-8") as f:
            body = f.read()
    else:
        body = os.environ.get("PR_BODY", "")
    bad = problems(body)
    if bad:
        print(f"FAIL: the description of {task}'s PR has no complete hand-off note:")
        for p in bad:
            print(f"  - {p}")
        print("Use the headings of .github/pull_request_template.md: " + ", ".join(f"'{n}'" for n in REQUIRED) + ".")
        print("Edit the PR description; this check reruns when it changes.")
        return 1
    print(f"ok: hand-off note of {task} has all {len(REQUIRED)} sections.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
