#!/usr/bin/env python3
"""Team status: one pinned-by-hand GitHub issue that shows whether the team is working and on what.

The record is the body of one open issue labelled `team-status`, titled "Team status (do not close)".
It is NOT the lead-lock issue (the lock script rewrites that body whole). The lead updates it with
`set` at the events listed in docs/team/lead.md; `lead_lock.py` writes the state at acquire and
release and stamps the heartbeat. Use the REST API only (`gh api`); GraphQL is blocked in Claude
Code sessions, so `gh issue edit` must never be used.

The repo is public: write task IDs and short plain descriptions only. Nothing from live-runs,
vendor data, customer data or secrets.

Commands (run from the repo root):
  show                         print the record
  set [--state S] [--task T] [--branch B] [--lock L]
      [--agent "name: task"]... [--pr "num | task | CI state | waiting on"]...
      [--needs "text"]... [--done "TASK: result"]
                               change fields; a list flag given at least once REPLACES that list
                               (use `--agent ""` to empty it); --done appends (last 3 kept)
  heartbeat                    refresh the heartbeat only (never creates the issue)
  --self-test                  offline checks (CI)

State is one of: idle, working, waiting for the user, blocked.
A record whose heartbeat is older than STALE_MINUTES (the lock's threshold) must not be trusted.
A failed write never blocks work: `set` prints a warning and exits 1; lead_lock.py ignores it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

LABEL = "team-status"
TITLE = "Team status (do not close)"
STALE_MINUTES = 60  # same threshold as the lead lock; do not add a second one
STATES = ("idle", "working", "waiting for the user", "blocked")
MAX_TEXT = 200
KEEP_DONE = 3
BEGIN, END = "<!-- team-status:begin -->", "<!-- team-status:end -->"
LOCAL_TZ = os.environ.get("TEAM_STATUS_TZ", "Asia/Jerusalem")


LL = None  # set by lead_lock.py to its own module object, so a patched or __main__ copy is the one used


def _ll():
    if LL is not None:
        return LL
    import lead_lock  # same folder; imported late so lead_lock can import this module lazily
    return lead_lock


def blank() -> dict:
    return {"state": "idle", "heartbeat": "", "lock": "free", "task": "", "branch": "",
            "agents": [], "prs": [], "needs": [], "done": []}


def clean(text: object) -> str:
    """One line, no backticks, and @mentions neutralised (this is a public repo: no pings)."""
    out = re.sub(r"[\r\n`]+", " ", str(text)).strip()[:MAX_TEXT]
    return re.sub(r"@(?=\w)", "@\u200b", out)


def parse(issue: dict | None) -> dict:
    rec = blank()
    if not issue:
        return rec
    m = re.search(re.escape(BEGIN) + r"\s*```json\s*(.*?)\s*```\s*" + re.escape(END),
                  issue.get("body") or "", re.DOTALL)
    try:
        data = json.loads(m.group(1)) if m else {}
    except json.JSONDecodeError:
        data = {}
    if isinstance(data, dict):
        rec.update({k: v for k, v in data.items() if k in rec})
    # a hand-edited record must not break every later update: fall back field by field
    if rec["state"] not in STATES:
        rec["state"] = "idle"
    for key in ("heartbeat", "lock", "task", "branch"):
        if not isinstance(rec[key], str):
            rec[key] = ""
    for key in ("agents", "prs", "needs", "done"):
        if not isinstance(rec[key], list):
            rec[key] = []
    return rec


def is_stale(rec: dict, at: datetime | None = None) -> bool:
    try:
        beat = datetime.fromisoformat(rec["heartbeat"])
    except (KeyError, ValueError, TypeError):
        return True
    if beat.tzinfo is None:
        beat = beat.replace(tzinfo=timezone.utc)
    return (at or datetime.now(timezone.utc)) - beat >= timedelta(minutes=STALE_MINUTES)


def local(stamp: str) -> str:
    try:
        t = datetime.fromisoformat(stamp)
    except (ValueError, TypeError):
        return "never"
    try:
        from zoneinfo import ZoneInfo
        return t.astimezone(ZoneInfo(LOCAL_TZ)).strftime("%Y-%m-%d %H:%M ") + LOCAL_TZ
    except Exception:  # no tz database: show UTC rather than fail
        return t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def render(rec: dict) -> str:
    def rows(items: list, empty: str = "none") -> str:
        return "\n".join(f"- {clean(i)}" for i in items) if items else f"- {empty}"
    return (
        f"If the heartbeat is older than {STALE_MINUTES} minutes, do not trust `working`: "
        "the session has probably stopped.\n"
        "Written by the lead (`scripts/team/team_status.py`); the heartbeat is also stamped by "
        "`lead_lock.py`. Public repo: task IDs and short descriptions only.\n\n"
        f"**State:** {rec['state']}\n\n"
        f"**Heartbeat:** {local(rec['heartbeat'])}\n\n"
        f"**Lock:** {clean(rec['lock'])}\n\n"
        f"**Current task:** {clean(rec['task']) or 'none'}"
        + (f" (branch `{clean(rec['branch'])}`)" if rec["branch"] else "") + "\n\n"
        f"**Active agents:**\n{rows(rec['agents'])}\n\n"
        f"**Open pull requests:**\n{rows(rec['prs'])}\n\n"
        f"**Needs from the user:**\n{rows(rec['needs'])}\n\n"
        f"**Last completed:**\n{rows(rec['done'])}\n\n"
        f"{BEGIN}\n```json\n{json.dumps(rec, indent=2)}\n```\n{END}\n"
    )


# ---- GitHub (REST only) ---------------------------------------------------

def find_issues() -> list[dict]:
    ll = _ll()
    # oldest first: a label listing can lag a new issue by seconds (see core issue #152)
    issues = ll.gh(f"repos/{ll.repo()}/issues?labels={LABEL}&state=open"
                   "&sort=created&direction=asc&per_page=10")
    return [i for i in issues or [] if "pull_request" not in i]


def find_issue() -> dict | None:
    found = find_issues()
    return found[0] if found else None


def close_extras(found: list[dict]) -> None:
    """Keep the oldest open record; close the others. Runs on every update, not only after a create."""
    ll = _ll()
    for dup in found[1:]:
        try:
            ll.gh(f"repos/{ll.repo()}/issues/{dup['number']}", "-X", "PATCH", body={"state": "closed"})
        except ll.GitHubError:
            pass


def ensure_issue() -> dict:
    ll = _ll()
    found = find_issues()
    if found:
        close_extras(found)
        return found[0]
    try:
        ll.gh(f"repos/{ll.repo()}/labels", "-X", "POST",
              body={"name": LABEL, "color": "0e8a16", "description": "Live team status record"})
    except ll.GitHubError:
        pass  # label already exists
    created = ll.gh(f"repos/{ll.repo()}/issues", "-X", "POST",
                    body={"title": TITLE, "labels": [LABEL], "body": render(blank())})
    ll.time.sleep(ll.CONFIRM_WAIT_SECONDS)
    found = find_issues()  # a second session may have created one at the same moment
    if found:
        close_extras(found)
        return found[0]
    return created  # the listing lags a new issue by seconds: use what the POST returned


def save(issue: dict, rec: dict) -> None:
    ll = _ll()
    ll.gh(f"repos/{ll.repo()}/issues/{issue['number']}", "-X", "PATCH", body={"body": render(rec)})


def apply(rec: dict, **fields: object) -> dict:
    """Return rec with the given fields changed. List fields replace; `done` appends."""
    out = dict(rec)
    for key in ("state", "lock", "task", "branch"):
        if fields.get(key) is not None:
            out[key] = clean(fields[key])
    if out["state"] not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}")
    for key in ("agents", "prs", "needs"):
        if fields.get(key) is not None:
            out[key] = [clean(i) for i in fields[key] if clean(i)]
    if fields.get("done"):
        out["done"] = (list(out["done"]) + [clean(fields["done"])])[-KEEP_DONE:]
    out["heartbeat"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return out


def update(**fields: object) -> dict:
    issue = ensure_issue()
    rec = apply(parse(issue), **fields)
    save(issue, rec)
    return rec


def update_quiet(**fields: object) -> None:
    """For lead_lock.py: the status must never block or fail the lock."""
    try:
        update(**fields)
    except Exception as exc:  # noqa: BLE001 - deliberately everything
        print(f"[team-status] warning: could not update the status ({exc})", file=sys.stderr)


def heartbeat_quiet() -> None:
    """Stamp the heartbeat on an existing record; never creates the issue."""
    try:
        issue = find_issue()
        if issue:
            rec = parse(issue)
            rec["heartbeat"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            save(issue, rec)
    except Exception:  # noqa: BLE001
        pass


# ---- CLI ------------------------------------------------------------------

def main(argv: list[str]) -> int:
    if argv and argv[0] == "--self-test":
        return self_test()
    ap = argparse.ArgumentParser(prog="team_status.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    sub.add_parser("heartbeat")
    s = sub.add_parser("set")
    s.add_argument("--state", choices=STATES)
    s.add_argument("--task")
    s.add_argument("--branch")
    s.add_argument("--lock")
    s.add_argument("--agent", action="append")
    s.add_argument("--pr", action="append")
    s.add_argument("--needs", action="append")
    s.add_argument("--done")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "show":
            rec = parse(find_issue())
            print(render(rec).split(BEGIN)[0].rstrip())
            if is_stale(rec):
                print("\nSTALE: the heartbeat is older than the limit; do not trust this record.")
        elif args.cmd == "heartbeat":
            heartbeat_quiet()
        else:
            update(state=args.state, task=args.task, branch=args.branch, lock=args.lock,
                   agents=args.agent, prs=args.pr, needs=args.needs, done=args.done)
            print("Team status updated.")
    except (_ll().GitHubError, ValueError) as exc:
        print(f"[team-status] warning: {exc}", file=sys.stderr)
        return 1
    return 0


# ---- offline self-test ----------------------------------------------------

class _FakeGH:
    """In-memory GitHub issues; stands in for lead_lock.gh so every call stays offline."""

    def __init__(self) -> None:
        self.issues: list[dict] = []
        self.lag = 0          # next N listings return nothing (a lagging label index)
        self.posts = 0        # issues created

    def __call__(self, path: str, *args: str, body: dict | None = None) -> object:
        method = args[args.index("-X") + 1] if "-X" in args else "GET"
        if path.endswith("/labels"):
            return {}
        m = re.search(r"/issues/(\d+)$", path)
        if m and method == "PATCH":
            issue = next(i for i in self.issues if i["number"] == int(m.group(1)))
            issue.update({k: v for k, v in (body or {}).items() if k in ("body", "state")})
            return issue
        if "/issues?" in path:
            if self.lag > 0:
                self.lag -= 1
                return []
            rows = [i for i in self.issues if i["state"] == "open" and LABEL in i["labels"]]
            return sorted(rows, key=lambda i: i["number"], reverse="direction=desc" in path)
        if path.endswith("/issues") and method == "POST":
            self.posts += 1
            issue = {"number": len(self.issues) + 1, "state": "open", "labels": list((body or {}).get("labels", [])),
                     "body": (body or {}).get("body", "")}
            self.issues.append(issue)
            return issue
        raise AssertionError(f"unexpected GitHub call: {method} {path}")


def self_test() -> int:
    failures: list[str] = []

    def check(name: str, ok: bool) -> None:
        print(("ok   " if ok else "FAIL ") + name)
        if not ok:
            failures.append(name)

    ll = _ll()
    now = datetime.now(timezone.utc).replace(microsecond=0)

    # render/parse round trip, and a hand-edited or missing block falls back to a blank record
    rec = apply(blank(), state="working", task="T212 team status", branch="T212-team-status",
                lock="held since 10:00", agents=["devops: script"],
                prs=["#5 | T212 | CI green | review"], needs=["merge PR #5"], done="T211: merged")
    check("round trip", parse({"body": render(rec)}) == rec)
    check("missing block gives blank", parse({"body": "nothing"}) == blank())
    check("broken json gives blank", parse({"body": f"{BEGIN}\n```json\n{{oops\n```\n{END}"}) == blank())
    bad = {"state": "busy", "heartbeat": "2026-01-01T00:00:00", "done": "x", "agents": 5, "task": 3}
    fixed = parse({"body": f"{BEGIN}\n```json\n{json.dumps(bad)}\n```\n{END}"})
    check("hand-edited record is normalised", fixed["state"] == "idle" and fixed["done"] == []
          and fixed["agents"] == [] and fixed["task"] == "")
    check("naive heartbeat does not raise", is_stale({"heartbeat": "2026-01-01T00:00:00"}, now))
    check("update works on a normalised record", apply(fixed, task="t")["task"] == "t")

    # fields
    try:
        apply(blank(), state="busy")
        check("bad state rejected", False)
    except ValueError:
        check("bad state rejected", True)
    check("text is one line, capped, no backticks", len(clean("a`\n" + "x" * 500)) == MAX_TEXT
          and "`" not in clean("a`b") and "\n" not in clean("a\nb"))
    check("pipes are kept", clean("5 | T212 | CI green") == "5 | T212 | CI green")
    check("@mentions are neutralised", "@x" not in clean("ping @someone") and "someone" in clean("ping @someone"))
    r = blank()
    for i in range(5):
        r = apply(r, done=f"T{i}: ok")
    check("keeps last three done", r["done"] == ["T2: ok", "T3: ok", "T4: ok"])
    with_agent = apply(blank(), agents=["a: x"])
    check("empty flag clears a list", apply(with_agent, agents=[""])["agents"] == [])
    check("unset flag keeps a list", apply(with_agent, task="t")["agents"] == ["a: x"])

    # staleness uses the lock's threshold
    fresh = {"heartbeat": (now - timedelta(minutes=STALE_MINUTES - 1)).isoformat()}
    old = {"heartbeat": (now - timedelta(minutes=STALE_MINUTES)).isoformat()}
    check("fresh heartbeat not stale", not is_stale(fresh, now))
    check("old heartbeat stale", is_stale(old, now))
    check("no heartbeat stale", is_stale({"heartbeat": ""}, now))
    check("threshold equals the lock's", STALE_MINUTES == ll.STALE_MINUTES)

    # everything below runs against a fake GitHub; any real subprocess (gh issue edit, curl, ...) is an error
    class _NoSleep:
        sleep = staticmethod(lambda _s: None)

    def no_subprocess(*a, **kw):
        raise AssertionError("a real subprocess was started")

    fake = _FakeGH()
    saved = (ll.gh, ll.repo, ll.time, ll.subprocess)
    ll.gh, ll.repo, ll.time = fake, (lambda: "o/r"), _NoSleep
    ll.subprocess = type("NoProc", (), {"run": staticmethod(no_subprocess), "SubprocessError": ll.subprocess.SubprocessError,
                                        "TimeoutExpired": ll.subprocess.TimeoutExpired})
    try:
        # create, then reuse
        got = update(state="working", task="T1")
        check("first update creates the issue", fake.posts == 1 and parse(fake.issues[0])["state"] == "working"
              and got["task"] == "T1")
        update(task="T2")
        check("second update reuses it", fake.posts == 1 and parse(fake.issues[0])["task"] == "T2")
        check("heartbeat updates an existing record", heartbeat_quiet() is None)

        # two open records: the oldest is kept and updated, the newer is closed (on any update, not only after a create)
        fake.issues.append({"number": 2, "state": "open", "labels": [LABEL], "body": render(blank())})
        update(task="T3")
        check("duplicates: oldest kept and updated", parse(fake.issues[0])["task"] == "T3"
              and fake.issues[0]["state"] == "open")
        check("duplicates: the newer one is closed", fake.issues[1]["state"] == "closed")

        # a lagging listing right after the create must not raise or create a second issue
        lag = _FakeGH()
        ll.gh = lag
        lag.lag = 2  # the first listing and the read-back after the create both come back empty
        got = update(state="working", task="T9")
        check("lagging listing: no error, one issue", lag.posts == 1 and got["task"] == "T9")
        update(task="T10")
        check("lagging listing: the next update reuses it", lag.posts == 1 and len(lag.issues) == 1)

        # heartbeat alone never creates the issue
        empty = _FakeGH()
        ll.gh = empty
        heartbeat_quiet()
        check("heartbeat does not create the issue", empty.posts == 0)

        # the lock code must not break if team_status is missing or GitHub is down
        saved_mod = sys.modules.get("team_status", False)
        sys.modules["team_status"] = None  # makes `import team_status` raise ImportError
        try:
            check("missing team_status.py is swallowed", ll._status(state="idle") is None
                  and ll._status_heartbeat() is None)
        finally:
            if saved_mod is False:
                sys.modules.pop("team_status", None)
            else:
                sys.modules["team_status"] = saved_mod

        def down(*args, **kw):
            raise ll.GitHubError("github down")
        calls: list[str] = []
        saved2 = (ll.find_issue, ll.save)
        ll.find_issue = lambda: {"number": 1, "body": ll.render({"session": "S", "heartbeat": now.isoformat()})}
        ll.save = lambda issue, lock: calls.append("save")
        ll.gh = down
        try:
            check("release survives a failing status write", ll.cmd_release(session="S") == 0 and calls == ["save"])
            check("failing set exits 1 with a warning, no crash", main(["set", "--task", "x"]) == 1)
        finally:
            ll.find_issue, ll.save = saved2
    finally:
        ll.gh, ll.repo, ll.time, ll.subprocess = saved

    print("\n" + ("self-test FAILED: " + ", ".join(failures) if failures else "self-test OK"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
