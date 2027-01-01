#!/usr/bin/env python3
"""Fail if any Alembic versions directory has more than one head or a broken revision graph.

Static check (no dependencies): parses `revision` and `down_revision` from each
migration file. A head is a revision no other revision names as its parent.
Also fails on: a revision cycle, a revision ID declared by two files, a parent that no file in the
directory defines, and a `revision` or `down_revision` that is assigned but cannot be read as a literal.
Files with no revision are skipped.
A versions directory counts when "migrations" (e.g. server/db/migrations/versions) or
"alembic" (e.g. backend/alembic/versions) is one of its parent folder names.
Usage: check_alembic_heads.py [root] | --self-test
"""
import ast
import sys
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

NAMES = ("revision", "down_revision")


def bound_names(node):
    """NAMES bound by this module-level statement, including inside if/try/for blocks."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return  # their assignments are local
    if isinstance(node, ast.AnnAssign) and node.value is None:
        return  # a bare annotation assigns nothing
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in NAMES:
        yield node.id
    for child in ast.iter_child_nodes(node):
        yield from bound_names(child)


def read_ids(path: Path):
    """Return (revision, down_revision, names assigned in a way that cannot be read)."""
    tree = ast.parse(path.read_text())
    values, unreadable = {}, set()
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        plain = [t.id for t in targets if isinstance(t, ast.Name) and t.id in NAMES]
        for name in plain:
            try:
                values[name] = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                unreadable.add(name)
        # anything else that binds a name (unpacking, +=, a block) is not a literal assignment
        others = list(bound_names(node))
        for name in plain:
            others.remove(name)
        unreadable.update(others)
    return values.get("revision"), values.get("down_revision"), sorted(unreadable)


def scan(versions: Path):
    """Return (heads, errors) for one versions directory."""
    graph, files, errors = {}, {}, []
    for f in sorted(versions.glob("*.py")):
        rev, down, unreadable = read_ids(f)
        errors.extend(f"{f.name}: {name} is not a literal" for name in unreadable)
        if not rev:
            continue
        if rev in files:
            errors.append(f"duplicate revision {rev}: {files[rev]} and {f.name}")
        files[rev] = f.name
        parents = down if isinstance(down, (tuple, list)) else [down] if down else []
        graph.setdefault(rev, set()).update(parents)
    for rev, parents in graph.items():
        errors.extend(f"{files[rev]}: parent {p} is not defined by any file" for p in sorted(parents - graph.keys()))
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as e:
        errors.append(f"revision cycle: {' -> '.join(e.args[1])}")
    return sorted(graph.keys() - set().union(*graph.values())), errors


def find_dirs(root: Path):
    return sorted(p for p in root.rglob("versions")
                  if p.is_dir() and ("migrations" in p.parts or "alembic" in p.parts)
                  and ".git" not in p.parts and "node_modules" not in p.parts)


def self_test() -> int:
    import contextlib
    import io
    import os
    import subprocess
    import tempfile
    from unittest import mock

    def mig(d: Path, name: str, rev: str, down) -> None:
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(f"revision = {rev!r}\ndown_revision = {down!r}\n")

    def run(*argv: str) -> tuple[int, str]:
        """main() in this process, so that coverage sees it."""
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["check_alembic_heads.py", *argv]), contextlib.redirect_stdout(out):
            rc = main()
        return rc, out.getvalue()

    def check(cond: bool, what: str) -> None:
        if not cond:
            print(f"self-test FAILED: {what}")
            raise SystemExit(1)

    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        mig(root / "server/db/migrations/versions", "a.py", "0001", None)
        mig(root / "server/db/migrations/versions", "b.py", "0002", "0001")
        mig(root / "backend/alembic/versions", "a.py", "0001", None)
        mig(root / "backend/alembic/versions", "b.py", "0002", "0001")
        mig(root / "docs/versions", "x.py", "9", None)       # not a migrations folder: ignored
        mig(root / "docs/versions", "y.py", "8", None)
        check(len(find_dirs(root)) == 2, "finds migrations/versions and alembic/versions, ignores docs/versions")
        rc, out = run(str(root))
        check(rc == 0 and "backend/alembic/versions: head 0002" in out, f"single heads pass: {out}")
        mig(root / "backend/alembic/versions", "c.py", "0003", "0001")  # second head under alembic/
        rc, out = run(str(root))
        check(rc == 1 and "FAIL" in out and "alembic/versions" in out, f"two heads under alembic/ fail: {out}")
        mig(root / "backend/alembic/versions", "c.py", "0003", "0002")  # fixed
        mig(root / "server/db/migrations/versions", "c.py", "0003", "0001")  # second head under migrations/
        rc, out = run(str(root))
        check(rc == 1 and "FAIL" in out and "migrations/versions" in out, f"two heads under migrations/ fail: {out}")
    with tempfile.TemporaryDirectory() as t:
        rc, out = run(t)
        check(rc == 0 and "nothing to check" in out, "no folders: passes with a note")
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        versions = root / "backend/alembic/versions"
        # annotated assignments (the current Alembic template) and a bare annotation
        versions.mkdir(parents=True)
        (versions / "a.py").write_text("revision: str = '0001'\ndown_revision: str | None = None\nbranch_labels: str\n")
        check(read_ids(versions / "a.py") == ("0001", None, []), "annotated assignments are read")
        (versions / "__init__.py").write_text("")  # no revision: not a migration
        check(scan(versions) == (["0001"], []), "a file without a revision is skipped")
        # two branches joined by a merge migration: one head
        mig(versions, "b.py", "0002", "0001")
        mig(versions, "c.py", "0003", "0001")
        check(scan(versions) == (["0002", "0003"], []), "two branches, two heads")
        mig(versions, "d.py", "0004", ("0002", "0003"))
        check(scan(versions) == (["0004"], []), "a merge migration (tuple) joins them")
        mig(versions, "d.py", "0004", ["0002", "0003"])
        check(scan(versions) == (["0004"], []), "a merge migration (list) joins them")
        (root / "empty/alembic/versions").mkdir(parents=True)
        for skipped in (".git", "node_modules"):
            (root / skipped / "alembic/versions").mkdir(parents=True)
        here = os.getcwd()
        os.chdir(root)
        try:
            rc, out = run()  # no argument: the current folder
        finally:
            os.chdir(here)
        check(rc == 0 and "head 0004" in out and "head (none)" in out, f"default root: {out}")
        check(".git" not in out and "node_modules" not in out, f"skipped folders: {out}")
        # the real command line, as CI runs it: the exit code reaches the shell
        mig(versions, "e.py", "0005", "0001")
        r = subprocess.run([sys.executable, __file__, str(root)], capture_output=True, text=True)
        check(r.returncode == 1 and "2 heads: 0004, 0005" in r.stdout, f"command line: {r.stdout}{r.stderr}")
    def broken(files: dict[str, str], expected: str) -> None:
        """A healthy chain 0001 -> 0002 plus `files` must fail with `expected`."""
        with tempfile.TemporaryDirectory() as t:
            versions = Path(t) / "backend/alembic/versions"
            mig(versions, "a.py", "0001", None)
            mig(versions, "b.py", "0002", "0001")
            for name, text in files.items():
                (versions / name).write_text(text)
            rc, out = run(t)
            check(rc == 1 and expected in out and "ok   " not in out, f"expected '{expected}': {rc} {out}")

    def src(rev: str, down) -> str:
        return f"revision = {rev!r}\ndown_revision = {down!r}\n"

    broken({"x.py": src("x", "y"), "y.py": src("y", "x")}, "revision cycle")  # next to the healthy chain
    broken({"x.py": src("x", "x")}, "revision cycle: x -> x")
    broken({"b.py": src("0002", "x"), "x.py": src("x", "0002")}, "revision cycle")  # no head at all
    broken({"c.py": src("0002", "0001")}, "duplicate revision 0002: b.py and c.py")
    broken({"c.py": src("0003", "gone")}, "c.py: parent gone is not defined")
    broken({"b.py": src("0002", ("0001", "gone"))}, "b.py: parent gone is not defined")
    broken({"c.py": "revision = make_id()\ndown_revision = '0001'\n"}, "c.py: revision is not a literal")
    broken({"c.py": "revision = '0003'\ndown_revision: str = BASE\n"}, "c.py: down_revision is not a literal")
    broken({"c.py": "revision = '0003'\ndown_revision = {[]}\n"}, "c.py: down_revision is not a literal")
    broken({"c.py": "revision, down_revision = '0003', '0001'\n"}, "c.py: revision is not a literal")
    broken({"c.py": "if True:\n    revision = '0003'\n"}, "c.py: revision is not a literal")
    broken({"c.py": "revision = '0003'\ndown_revision = '0001'\nrevision += 'x'\n"}, "c.py: revision is not a literal")
    with tempfile.TemporaryDirectory() as t:
        versions = Path(t) / "alembic/versions"
        versions.mkdir(parents=True)
        (versions / "a.py").write_text("x = revision = '0001'\ndown_revision = None\n"
                                       "def upgrade():\n    revision = make_id()\n")
        check(scan(versions) == (["0001"], []), "chained literal assignment is read; function locals are ignored")
    print("self-test ok")
    return 0


def main() -> int:
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    failed = False
    dirs = find_dirs(root)
    if not dirs:
        print("No Alembic versions directories found; nothing to check.")
        return 0
    for d in dirs:
        heads, errors = scan(d)
        for error in errors:
            failed = True
            print(f"FAIL {d}: {error}")
        if len(heads) > 1:
            failed = True
            print(f"FAIL {d}: {len(heads)} heads: {', '.join(heads)}")
        elif not errors:
            print(f"ok   {d}: head {heads[0] if heads else '(none)'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
