#!/usr/bin/env python3
"""Check an agent's Evidence before review: does its commit change only what its task allows?

The lead runs this on the commit hash an agent reports (lead.md, Workflow step 4b), before opening the PR.
It reuses the CI scope check (scripts/ci/check_task_scope.py): the spec is read from the BASE ref, the
allowed files are the spec's files_touched plus docs/tasks/<ID>.md, and the diff is base...commit with
--no-renames. With --claimed, it also fails when the files the agent listed differ from what the commit
really changes. It only reads git; it changes nothing.

Usage: check_evidence.py <task-id> <commit> <base-ref> [--claimed "a.py,b.py"]
       (claimed paths are repo-relative, as git prints them; a rename is its old and its new path)
       check_evidence.py --self-test
Exit 0 = ok, 1 = a problem (printed), 2 = usage.
"""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCOPE_PATH = os.path.join(HERE, "..", "ci", "check_task_scope.py")


def load_scope():
    spec = importlib.util.spec_from_file_location("check_task_scope", SCOPE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_git(*args: str, cwd: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd)


def evidence(task: str, commit: str, base: str, claimed: list[str] | None, cwd: str | None = None) -> list[str]:
    """Return a list of problems (empty = ok)."""
    scope = load_scope()
    if not re.fullmatch(scope.TASK_ID, task):
        return [f"'{task}' is not a task ID"]
    if run_git("cat-file", "-e", f"{commit}^{{commit}}", cwd=cwd).returncode != 0:
        return [f"commit {commit} not found"]
    if run_git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", cwd=cwd).returncode != 0:
        return [f"base ref {base} not found"]
    spec = run_git("show", f"{base}:docs/tasks/{task}.yml", cwd=cwd)
    if spec.returncode != 0:
        return [f"docs/tasks/{task}.yml not found on {base}"]
    try:
        allowed = scope.allowed_from_spec(spec.stdout, task)
    except scope.yaml.YAMLError as e:
        return [f"docs/tasks/{task}.yml on {base} is not valid YAML: {e}"]
    if not allowed:
        return [f"docs/tasks/{task}.yml on {base} has no files_touched"]
    diff = run_git("diff", "--name-only", "-z", "--no-renames", f"{base}...{commit}", cwd=cwd)
    if diff.returncode != 0:
        return [f"cannot diff {base}...{commit}: {diff.stderr.strip()}"]
    changed = scope.parse_z(diff.stdout)
    problems = []
    if not changed:
        problems.append(f"{commit} changes no files against {base}")
    problems += [f"outside files_touched: {f!r}" for f in scope.outside(changed, allowed)]
    if claimed is not None:
        claimed_set, changed_set = set(claimed), set(changed)
        problems += [f"claimed but not changed: {f!r}" for f in sorted(claimed_set - changed_set)]
        problems += [f"changed but not claimed: {f!r}" for f in sorted(changed_set - claimed_set)]
    return problems


def self_test() -> int:
    def sh(cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    def write(cwd, path, text):
        full = os.path.join(cwd, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)

    with tempfile.TemporaryDirectory() as d:
        sh(d, "init", "-q", "-b", "main")
        sh(d, "config", "user.email", "t@example.invalid")
        sh(d, "config", "user.name", "t")
        write(d, "docs/tasks/T1.yml", "id: T1\nfiles_touched:\n  - app/a.py\n  - app/sub/**\n")
        write(d, "README", "x\n")
        sh(d, "add", "-A"); sh(d, "commit", "-qm", "base")
        sh(d, "checkout", "-qb", "T1-x")
        write(d, "app/a.py", "1\n"); write(d, "app/sub/deep/b.py", "2\n"); write(d, "docs/tasks/T1.md", "h\n")
        sh(d, "add", "-A"); sh(d, "commit", "-qm", "ok")
        good = run_git("rev-parse", "HEAD", cwd=d).stdout.strip()
        cases = [
            (evidence("T1", good, "main", None, cwd=d) == [], "in-scope commit passes"),
            (evidence("T1", good, "main", ["app/a.py", "app/sub/deep/b.py", "docs/tasks/T1.md"], cwd=d) == [],
             "matching claim passes"),
            (any("claimed but not changed" in p for p in evidence("T1", good, "main", ["app/a.py", "app/c.py", "app/sub/deep/b.py", "docs/tasks/T1.md"], cwd=d)),
             "a claimed file the commit doesn't change fails"),
            (any("changed but not claimed" in p for p in evidence("T1", good, "main", ["app/a.py"], cwd=d)),
             "a changed file the claim leaves out fails"),
            (evidence("T1", "0" * 40, "main", None, cwd=d) == ["commit " + "0" * 40 + " not found"], "unknown commit fails"),
            (evidence("T2", good, "main", None, cwd=d) == ["docs/tasks/T2.yml not found on main"], "missing spec fails"),
            (evidence("t1", good, "main", None, cwd=d) == ["'t1' is not a task ID"], "bad task ID fails"),
        ]
        write(d, "README", "changed\n")
        sh(d, "add", "-A"); sh(d, "commit", "-qm", "out")
        bad = run_git("rev-parse", "HEAD", cwd=d).stdout.strip()
        cases.append((evidence("T1", bad, "main", None, cwd=d) == ["outside files_touched: 'README'"], "out-of-scope file fails"))
        cases.append((evidence("T1", good, "nosuch", None, cwd=d) == ["base ref nosuch not found"], "unknown base fails plainly"))
        sh(d, "checkout", "-q", "main"); sh(d, "checkout", "-qb", "T1-mv")
        os.makedirs(os.path.join(d, "app", "sub"), exist_ok=True); sh(d, "mv", "README", "app/sub/readme.txt"); sh(d, "commit", "-qm", "rename into scope")
        mv = run_git("rev-parse", "HEAD", cwd=d).stdout.strip()
        cases.append((evidence("T1", mv, "main", None, cwd=d) == ["outside files_touched: 'README'"],
                      "a rename from outside the scope flags its old path"))
        sh(d, "checkout", "-q", "main"); sh(d, "checkout", "-qb", "T3-bad")
        write(d, "docs/tasks/T3.yml", "files_touched: [\n"); sh(d, "add", "-A"); sh(d, "commit", "-qm", "bad spec")
        sh(d, "branch", "-f", "badbase", "HEAD")
        cases.append((evidence("T3", "HEAD", "badbase", None, cwd=d)[0].startswith("docs/tasks/T3.yml on badbase is not valid YAML"),
                      "invalid spec YAML fails without a traceback"))
        sh(d, "checkout", "-q", "main")
        write(d, "docs/tasks/T1.yml", "id: T1\nfiles_touched:\n  - app/a.py\n  - app/sub/**\n  - README\n")
        cases.append((evidence("T1", bad, "main", None, cwd=d) == ["outside files_touched: 'README'"],
                      "an uncommitted spec change does not widen the scope"))
    failed = [what for ok, what in cases if not ok]
    for what in failed:
        print(f"self-test FAILED: {what}")
    if failed:
        return 1
    print(f"self-test ok: {len(cases)} cases")
    return 0


def main(argv: list[str]) -> int:
    if argv == ["--self-test"]:
        return self_test()
    claimed = None
    if "--claimed" in argv:
        i = argv.index("--claimed")
        if i + 1 >= len(argv):
            print(__doc__)
            return 2
        claimed = [f.strip() for f in argv[i + 1].split(",") if f.strip()]
        argv = argv[:i] + argv[i + 2:]
    if len(argv) != 3:
        print(__doc__)
        return 2
    task, commit, base = argv
    problems = evidence(task, commit, base, claimed)
    if problems:
        print(f"FAIL: {task} at {commit} (base {base}):")
        for p in problems:
            print(f"  {p}")
        return 1
    print(f"ok: {task} at {commit} changes only files its spec on {base} allows" + (", matching the claim." if claimed is not None else "."))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
