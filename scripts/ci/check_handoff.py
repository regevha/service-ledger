#!/usr/bin/env python3
"""Fail a task PR whose description has no hand-off note.

A task PR (branch starts with a task ID, as classified by check_task_scope.py) must carry these
sections in its description, each as a Markdown heading (level 1-3) with real content under it:
  What changed | Unverified | Open requests | For the next agent
Template: .github/pull_request_template.md. HTML comments (the template's hints) do not count as
content, and neither do sub-headings or an empty code fence; headings inside code fences are ignored (a fence
closes only on its own character, at least as long as the opening). Write "None" where there is nothing to say.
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
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
ANY_HEADING = re.compile(r"^\s{0,3}#{1,6}(\s|$)")
NONE = re.compile(r"^\W*none\W*$", re.IGNORECASE)
ISSUE_REF = re.compile(r"(?:^|[^\w&])#\d+\b|/issues/\d+")


def fence_lines(lines: list[str]):
    """Yield (line, kind): "text" outside fences, "marker" opening or closing one, "code" inside."""
    fence = None
    for line in lines:
        m = FENCE.match(line)
        if fence is None:
            fence = m.group(1) if m else None
            yield line, "marker" if m else "text"
        elif m and m.group(1).startswith(fence):  # same character, at least the opening length
            fence = None
            yield line, "marker"
        else:
            yield line, "code"


def has_content(text: str) -> bool:
    """True if something other than sub-headings, fence markers and blank lines is there."""
    for line, kind in fence_lines(text.splitlines()):
        if kind == "marker":
            m = FENCE.match(line)
            if m.group(1) in line[m.end():]:  # ```None``` on one line is inline code, so it is text
                return True
        elif line.strip() and (kind == "code" or not ANY_HEADING.match(line)):
            return True
    return False


def sections(body: str) -> dict[str, str]:
    """Map normalised heading -> content (HTML comments removed, stripped) for the first heading of each name."""
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    found: dict[str, list[str]] = {}
    current: tuple[str, int] | None = None
    for line, kind in fence_lines(body.splitlines()):
        m = HEADING.match(line) if kind == "text" else None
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
        elif not has_content(text):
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


def main_test() -> None:
    """main() against a real git repo in a temp dir, run in this process so that coverage sees it."""
    import contextlib
    import io
    import subprocess
    import tempfile
    from unittest import mock

    def run(*argv: str, body: str | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.dict(os.environ), mock.patch.object(sys, "argv", ["check_handoff.py", *argv]):
            os.environ.pop("PR_BODY", None)
            if body is not None:
                os.environ["PR_BODY"] = body
            with contextlib.redirect_stdout(out):
                rc = main()
        return rc, out.getvalue()

    def sh(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                        *args], check=True, capture_output=True)

    here = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            sh("init", "-q", "-b", "main")
            os.makedirs("docs/team")
            with open(scope.EXEMPTIONS_PATH, "w", encoding="utf-8") as f:
                f.write("dependabot/\n")
            sh("add", "-A")
            sh("commit", "-q", "-m", "base")
            rc, out = run("T07-x", "main", body=GOOD)
            check(rc == 0 and "all 4 sections" in out, f"complete note passes: {out}")
            rc, out = run("T07-x", "main", body="## What changed\nx\n")
            check(rc == 1 and "missing section 'Unverified'" in out, f"incomplete note fails: {out}")
            rc, out = run("T07-x", "main")
            check(rc == 1 and "missing section 'What changed'" in out, f"no PR_BODY fails: {out}")
            with open("body.md", "w", encoding="utf-8") as f:
                f.write(GOOD)
            rc, out = run("T07-x", "main", "--body-file", "body.md")
            check(rc == 0, f"--body-file is read: {out}")
            rc, out = run("--body-file", "body.md", "T07-x", "main", body="")
            check(rc == 0, f"--body-file may come first and wins over PR_BODY: {out}")
            for branch, kind in (("spec-T9-x", "housekeeping"), ("dependabot/x", "exempt")):
                rc, out = run(branch, "main")
                check(rc == 0 and f"is a {kind} branch" in out, f"{branch} needs no note: {out}")
            rc, out = run("feature-x", "main", body=GOOD)
            check(rc == 1 and "carries no task ID" in out, f"invalid branch name fails: {out}")
            rc, out = run("T07-x", "no-such-ref", body=GOOD)
            check(rc == 1 and "cannot read" in out, f"bad base ref fails: {out}")
        finally:
            os.chdir(here)
    rc, out = run("T07-x", "main", "--body-file")
    check(rc == 2 and "needs a path" in out, "--body-file without a path")
    for argv in ((), ("T07-x",), ("a", "b", "c")):
        rc, out = run(*argv)
        check(rc == 2 and "Usage" in out, f"wrong arguments: {argv}")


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
    # a repeated heading: the first one counts
    check(problems(GOOD + "\n## What changed\n") == [], "a later empty repeat is ignored")
    check(len(problems(GOOD.replace("Added the thing.", "") + "\n## What changed\nLate.\n")) == 1,
          "a later filled repeat does not rescue an empty section")
    # sub-headings and empty code fences are not content
    empty_fail = ["section 'What changed' is empty (write what applies, or 'None')"]
    for filler in ("### Details", "### Details\n\n#### More", "```\n```", "```text\n\n```", "~~~\n~~~",
                   "````\n````", "### Details\n```\n```", "```"):
        body = GOOD.replace("Added the thing.", filler)
        if filler == "```":  # an unclosed fence hides what follows, so it goes in the last section
            body = GOOD.split("Use `foo()`.")[0] + filler
            check(problems(body) == ["section 'For the next agent' is empty (write what applies, or 'None')"],
                  "a lone unclosed fence is empty")
        else:
            check(problems(body) == empty_fail, f"not content: {filler!r}: {problems(body)}")
    for filler in ("```\nmake test\n```", "```\n# a comment in code\n```", "#12 done",
                   "### Details\ntext"):
        check(problems(GOOD.replace("Added the thing.", filler)) == [], f"content: {filler!r}")
    one_line = GOOD.split("Use `foo()`.")[0] + "```None```"
    check(problems(one_line) == [], "a one-line ```span``` is text")
    # a fence closes only on the same character with at least the opening length
    hidden = GOOD.replace("```", "'''")
    for opening, inner in (("````", "```"), ("~~~~", "~~~"), ("```", "~~~"), ("~~~", "```")):
        check(len(problems(f"{opening}\n{inner}\n{hidden}\n{opening}\n")) == 4,
              f"{inner} does not close {opening}")
    for opening, closing in (("```", "````"), ("~~~", "~~~~")):
        check(problems(f"{opening}\ncode\n{closing}\n{GOOD}") == [], f"{closing} closes {opening}")
    main_test()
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
