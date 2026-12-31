#!/usr/bin/env python3
"""Fail if an agent definition has broken frontmatter or no turn cap.

Every .md file under .claude/agents/ (subfolders included) must start with a frontmatter block (a `---` line, YAML, a `---` line) that
parses to a mapping, with `maxTurns` set to a positive integer. A typical mistake is an unquoted ": "
inside `description`, which is not valid YAML. Agent names are not checked, so a repo with its own
agents passes. A repo with no agent files passes with a note. A root that is not a folder, or has no .git
(so not a repo root), fails: otherwise a wrong path would pass without checking anything.
Usage: check_agent_files.py [root] | --self-test
"""
import sys
from pathlib import Path

import yaml

AGENTS_DIR = Path(".claude/agents")


def frontmatter(text: str) -> str | None:
    """The text between the opening `---` (first line) and the next `---` line; None if there is no such block."""
    lines = text.split("\n")
    if lines[0].rstrip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            return "\n".join(lines[1:i])
    return None


def problem(text: str) -> str | None:
    """Why this agent file is rejected, or None if it is fine."""
    block = frontmatter(text)
    if block is None:
        return "no frontmatter block ('---' as the first line, closed by another '---' line)"
    try:
        data = yaml.safe_load(block)
    except (yaml.YAMLError, ValueError) as e:  # ValueError: e.g. an impossible date
        reason = " ".join(str(e).split())
        return f"frontmatter is not valid YAML (quote values that contain ': '): {reason}"
    if not isinstance(data, dict):
        return "frontmatter is not a mapping of keys to values"
    if "maxTurns" not in data:
        return "maxTurns is missing"
    turns = data["maxTurns"]
    # bool is a subclass of int: `maxTurns: true` must not count as 1
    if not isinstance(turns, int) or isinstance(turns, bool) or turns <= 0:
        return f"maxTurns must be a positive integer, got {turns!r}"
    return None


def self_test() -> int:
    import contextlib
    import io
    import tempfile
    from unittest import mock

    def check(cond: bool, what: str) -> None:
        if not cond:
            print(f"self-test FAILED: {what}")
            raise SystemExit(1)

    def agent(front: str) -> str:
        return f"---\n{front}\n---\nBody.\n"

    def run(*argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["check_agent_files.py", *argv]), contextlib.redirect_stdout(out):
            rc = main()
        return rc, out.getvalue()

    good = 'name: x\ndescription: "Does a: b"\nmaxTurns: 40'
    check(problem(agent(good)) is None, "good file passes")
    check(problem(agent(good).replace("\n", "\r\n")) is None, "CRLF passes")
    check(problem(agent("name: any-other-name\nmaxTurns: 1")) is None, "agent names are not checked")
    check("not valid YAML" in str(problem(agent("description: Reviews: code\nmaxTurns: 40"))), "unquoted ': ' fails")
    check("not valid YAML" in str(problem(agent("since: 2026-13-45\nmaxTurns: 40"))), "impossible date fails")
    for text in ("Body only.\n", "", "\n" + agent(good), "---\nmaxTurns: 4\n"):
        check("no frontmatter" in str(problem(text)), f"no frontmatter block: {text!r}")
    for front in ("", "- a\n- b", "just text"):
        check("not a mapping" in str(problem(agent(front))), f"not a mapping: {front!r}")
    check(problem(agent("name: x")) == "maxTurns is missing", "missing maxTurns fails")
    for value in ("0", "-5", "1.5", '"40"', "true", "many", ""):
        check("positive integer" in str(problem(agent(f"maxTurns: {value}"))), f"maxTurns {value!r} fails")
    # a '---' rule in the body does not extend the frontmatter
    check(problem(agent(good) + "\n---\nkey: a: b\n") is None, "only the first block is read")

    with tempfile.TemporaryDirectory() as d:
        rc, out = run(d)
        check(rc == 1 and "not a repository root" in out, f"a folder without .git fails: {out}")
        rc, out = run(str(Path(d) / "no-such-folder"))
        check(rc == 1 and "not a repository root" in out, f"a missing root fails: {out}")
        (Path(d) / "file").write_text("x", encoding="utf-8")
        rc, out = run(str(Path(d) / "file"))
        check(rc == 1 and "not a repository root" in out, f"a file as root fails: {out}")
        (Path(d) / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")  # as in a worktree
        rc, out = run(d)
        check(rc == 0 and "nothing to check" in out, f"a repo with no agents folder passes: {out}")
        (Path(d) / ".git").unlink()
        (Path(d) / ".git").mkdir()
        agents = Path(d) / ".claude/agents"  # spelled out, not AGENTS_DIR: a typo there must fail here
        agents.mkdir(parents=True)
        (agents / "mine.md").write_text(agent(good), encoding="utf-8")
        (agents / "notes.txt").write_text("not an agent", encoding="utf-8")
        rc, out = run(d)
        check(rc == 0 and "1 agent file(s)" in out, f"good folder passes: {out}")
        (agents / "team").mkdir()
        (agents / "team" / "nested.md").write_text(agent("name: nested"), encoding="utf-8")
        rc, out = run(d)
        check(rc == 1 and "nested.md: maxTurns is missing" in out, f"nested agent files are checked: {out}")
        (agents / "team" / "nested.md").write_text(agent(good), encoding="utf-8")
        rc, out = run(d)
        check(rc == 0 and "2 agent file(s)" in out, f"good nested file passes: {out}")
        (agents / "bad.md").write_text(agent("description: a: b"), encoding="utf-8")
        (agents / "latin1.md").write_bytes(b"---\nname: \xe9\n---\n")
        rc, out = run(d)
        check(rc == 1 and "bad.md" in out and "latin1.md" in out and "mine.md" not in out, f"bad files named: {out}")
    rc, out = run("a", "b")
    check(rc == 2 and "Usage" in out, "too many arguments")
    print("self-test ok")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if args == ["--self-test"]:
        return self_test()
    if len(args) > 1:
        print("Usage: check_agent_files.py [root] | --self-test")
        return 2
    root = Path(args[0] if args else ".")
    if not root.is_dir() or not (root / ".git").exists():  # .git is a file in a worktree
        print(f"FAIL: {root.resolve()} is not a repository root (not a folder, or no .git in it).")
        return 1
    folder = root / AGENTS_DIR
    files = sorted(folder.rglob("*.md"))
    if not files:
        print(f"No agent files in {folder}; nothing to check.")
        return 0
    failed = False
    for f in files:
        try:
            why = problem(f.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            why = f"cannot be read as UTF-8 text: {e}"
        if why:
            failed = True
            print(f"FAIL {f}: {why}")
    if failed:
        return 1
    print(f"ok: {len(files)} agent file(s) have valid frontmatter and a positive maxTurns.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
