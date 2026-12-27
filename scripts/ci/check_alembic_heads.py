#!/usr/bin/env python3
"""Fail if any Alembic versions directory has more than one head.

Static check (no dependencies): parses `revision` and `down_revision` from each
migration file. A head is a revision no other revision names as its parent.
A versions directory counts when "migrations" (e.g. server/db/migrations/versions) or
"alembic" (e.g. backend/alembic/versions) is one of its parent folder names.
Usage: check_alembic_heads.py [root] | --self-test
"""
import ast
import sys
from pathlib import Path


def read_ids(path: Path):
    tree = ast.parse(path.read_text())
    values = {}
    for node in tree.body:
        target = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        if isinstance(target, ast.Name) and target.id in ("revision", "down_revision") and value is not None:
            try:
                values[target.id] = ast.literal_eval(value)
            except ValueError:
                pass
    return values.get("revision"), values.get("down_revision")


def heads_for(versions: Path):
    revisions, parents = set(), set()
    for f in sorted(versions.glob("*.py")):
        rev, down = read_ids(f)
        if not rev:
            continue
        revisions.add(rev)
        if isinstance(down, (tuple, list)):
            parents.update(down)
        elif down:
            parents.add(down)
    return sorted(revisions - parents)


def find_dirs(root: Path):
    return sorted(p for p in root.rglob("versions")
                  if p.is_dir() and ("migrations" in p.parts or "alembic" in p.parts)
                  and ".git" not in p.parts and "node_modules" not in p.parts)


def self_test() -> int:
    import subprocess
    import tempfile

    def mig(d: Path, name: str, rev: str, down) -> None:
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(f"revision = {rev!r}\ndown_revision = {down!r}\n")

    def run(root: Path) -> tuple[int, str]:
        r = subprocess.run([sys.executable, __file__, str(root)], capture_output=True, text=True)
        return r.returncode, r.stdout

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
        rc, out = run(root)
        check(rc == 0 and "backend/alembic/versions: head 0002" in out, f"single heads pass: {out}")
        mig(root / "backend/alembic/versions", "c.py", "0003", "0001")  # second head under alembic/
        rc, out = run(root)
        check(rc == 1 and "FAIL" in out and "alembic/versions" in out, f"two heads under alembic/ fail: {out}")
        mig(root / "backend/alembic/versions", "c.py", "0003", "0002")  # fixed
        mig(root / "server/db/migrations/versions", "c.py", "0003", "0001")  # second head under migrations/
        rc, out = run(root)
        check(rc == 1 and "FAIL" in out and "migrations/versions" in out, f"two heads under migrations/ fail: {out}")
    with tempfile.TemporaryDirectory() as t:
        rc, out = run(Path(t))
        check(rc == 0 and "nothing to check" in out, "no folders: passes with a note")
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
        heads = heads_for(d)
        if len(heads) > 1:
            failed = True
            print(f"FAIL {d}: {len(heads)} heads: {', '.join(heads)}")
        else:
            print(f"ok   {d}: head {heads[0] if heads else '(none)'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
