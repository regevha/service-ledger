"""Opt-in, machine-local model selection: which provider reads reports, and which model
and reasoning level each task uses. Only provider IDs and model choices are stored,
never a credential."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, get_args

if TYPE_CHECKING:
    from app.config import Settings


def claude_status(api_key: str, model: str) -> Literal["needs_key", "verified", "unavailable"]:
    if not api_key:
        return "needs_key"
    from anthropic import Anthropic, APIError

    try:
        with Anthropic(api_key=api_key, timeout=4, max_retries=0) as client:
            client.models.retrieve(model)
    except APIError:
        return "unavailable"
    return "verified"


class LocalCallError(RuntimeError):
    """A failed CLI attempt with only its structured, content-free usage/identity metadata."""

    def __init__(self, message: str, response: Any) -> None:
        super().__init__(message)
        self.response = response


Provider = Literal["codex", "claude", "claude_cli"]
PROVIDERS: tuple[Provider, ...] = get_args(Provider)
# "not_subscription": the Claude CLI is signed in, but with an API key, a console account or
# a cloud provider rather than a claude.ai account, so it is not offered (a safeguard against
# routing reports to an API or cloud account by accident, not a promise about charges).
CliStatus = Literal["missing", "sign_in_needed", "not_subscription", "ready", "unavailable"]

# The five kinds of model call. The four document tasks share the "Read reports" group
# rule unless one has a rule of its own; search is its own group.
Group = Literal["document", "search"]
Task = Literal["classify", "extract", "translate", "language_check", "search"]
TASKS: tuple[Task, ...] = get_args(Task)
GROUP_OF: dict[Task, Group] = {
    "classify": "document", "extract": "document", "translate": "document",
    "language_check": "document", "search": "search",
}
RULE_KEYS: tuple[str, ...] = ("document", "classify", "extract", "translate", "language_check", "search")
# The `verb` call sites already pass to call_claude_tool, for callers that give no task.
TASK_BY_VERB: dict[str, Task] = {
    "classify": "classify", "extract": "extract", "translate": "translate",
    "check the language of": "language_check", "search": "search",
}


def saved_provider(path: Path) -> Provider | None:
    try:
        selected = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    for provider in PROVIDERS:
        if selected == provider:
            return provider
    return None


def save_provider(path: Path, provider: Provider) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        tmp = Path(pending.name)
        pending.write(provider.encode("ascii"))
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


# ---- finding the CLIs -------------------------------------------------------------

# File names the winget package installs the Codex CLI under (it adds no `codex` alias).
_WINGET_NAMES = ("codex-x86_64-pc-windows-msvc", "codex-aarch64-pc-windows-msvc")
# Launchers that run through cmd.exe or PowerShell; never started directly, because
# cmd.exe re-parses their arguments (the prompt schema and model flags).
_SCRIPT_SUFFIXES = (".cmd", ".bat", ".ps1")


def _npm_native(launcher: Path, scope: str, names: set[str]) -> str | None:
    """The real program behind an npm launcher (`codex.cmd`), in the package folder."""
    package = launcher.parent / "node_modules" / scope
    if not package.is_dir():
        return None
    found = sorted(str(path) for path in package.glob("*/**/*.exe") if path.name.lower() in names)
    return found[0] if found else None


def _find_cli(configured: Path | None, name: str, alternates: tuple[str, ...], npm_scope: str,
              npm_names: set[str]) -> str | None:
    if configured is not None:
        return str(configured) if configured.is_file() else None
    found = shutil.which(name)
    if found and not found.lower().endswith(_SCRIPT_SUFFIXES):
        return found
    for alternate in alternates:
        if program := shutil.which(alternate):
            return program
    return _npm_native(Path(found), npm_scope, npm_names) if found else None


def codex_executable() -> str | None:
    """The Codex CLI program to start, or None when this server cannot find one.

    The same answer serves the sign-in check, the model list and report reading, so a
    provider shown as ready is one that can run. Order: the CODEX_EXECUTABLE setting;
    `codex` on PATH when it is a program; the winget package's file name; the program
    behind npm's `codex.cmd`."""
    from app.config import get_settings

    return _find_cli(get_settings().codex_executable, "codex", _WINGET_NAMES, "@openai",
                     {"codex.exe", *(name + ".exe" for name in _WINGET_NAMES)})


def claude_cli_executable() -> str | None:
    """The Claude Code CLI program to start, or None. Same rules as codex_executable:
    the CLAUDE_CLI_EXECUTABLE setting, `claude` on PATH when it is a program, or the
    program behind npm's `claude.cmd`; never the launcher script itself."""
    from app.config import get_settings

    return _find_cli(get_settings().claude_cli_executable, "claude", (), "@anthropic-ai", {"claude.exe"})


# CLI subprocesses see normal OS paths and the account's native login storage, not
# application credentials, inherited provider overrides, shell preloads or proxy endpoints.
_CLI_OS_ENV = frozenset({
    "APPDATA", "COMSPEC", "HOME", "HOMEDRIVE", "HOMEPATH", "LANG", "LC_ALL", "LC_CTYPE",
    "LOCALAPPDATA", "LOGNAME", "PATH", "PATHEXT", "PROGRAMDATA", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "USER",
    "USERNAME", "USERPROFILE", "WINDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME",
    "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
})


def cli_environment() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name.upper() in _CLI_OS_ENV}


def codex_status() -> CliStatus:
    executable = codex_executable()
    if not executable:
        return "missing"
    try:
        result = subprocess.run(
            [executable, "login", "status"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4, check=False, env=cli_environment(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"
    return "ready" if result.returncode == 0 else "sign_in_needed"


def claude_cli_status() -> CliStatus:
    """Whether the Claude CLI is signed in with a claude.ai account. Reads only `loggedIn`,
    `authMethod` and `apiProvider` from `claude auth status --json`; the account details it
    also prints are never kept or logged."""
    executable = claude_cli_executable()
    if not executable:
        return "missing"
    try:
        result = subprocess.run(
            [executable, "auth", "status", "--json"], stdin=subprocess.DEVNULL, capture_output=True,
            # `claude auth status` takes 3-7 s on a typical Windows machine, more when it is busy.
            text=True, encoding="utf-8", timeout=20, check=False, env=cli_environment(),
        )
        status = json.loads(result.stdout)
        logged_in = status.get("loggedIn")
        subscription = status.get("authMethod") == "claude.ai" and status.get("apiProvider") == "firstParty"
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return "unavailable"
    if logged_in is True:
        return "ready" if subscription else "not_subscription"
    return "sign_in_needed" if logged_in is False else "unavailable"


# ---- model rules --------------------------------------------------------------------

def _rules_path(path: Path, provider: Provider) -> Path:
    return path.with_name(f"{path.name}.{provider}-models.json")


MAX_DAILY_JOB_CAP = 60


def _cap_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.job-limit.json")


def saved_daily_job_cap(path: Path) -> int | None:
    """The daily job limit saved on the Model provider screen, or None when
    none is saved or the file cannot be read, so the server setting applies."""
    try:
        value = json.loads(_cap_path(path).read_text(encoding="utf-8")).get("daily_job_cap")
    except (OSError, ValueError, AttributeError):
        return None
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_DAILY_JOB_CAP:
        return value
    return None


def save_daily_job_cap(path: Path, cap: int | None) -> None:
    """Save the daily job limit, or remove it (None) so the server setting applies again."""
    target = _cap_path(path)
    if cap is not None and (isinstance(cap, bool) or not 1 <= cap <= MAX_DAILY_JOB_CAP):
        raise ValueError("Local cap must be between 1 and 60")
    if cap is None:
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as pending:
        tmp = Path(pending.name)
        pending.write(json.dumps({"daily_job_cap": cap}).encode("ascii"))
    try:
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def local_cap_ceiling(settings: Any) -> int:
    configured = settings.daily_job_cap
    return min(configured, MAX_DAILY_JOB_CAP) if configured > 0 else MAX_DAILY_JOB_CAP


def daily_job_cap(settings: Any) -> int:
    """Local settings may lower, never raise or disable, the server's limit."""
    path = settings.local_model_provider_file
    if path is None:
        return settings.daily_job_cap
    ceiling = local_cap_ceiling(settings)
    saved = saved_daily_job_cap(path)
    return ceiling if saved is None else min(saved, ceiling)


SEARCH_CALLS_KEPT = 20
_search_log_lock = threading.Lock()


def _search_log_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.search-calls.json")


def recent_search_calls(path: Path) -> list[dict[str, Any]]:
    """The last AI search calls on this computer, newest first: each an `id`, the time `at`
    (ISO 8601) and the `call` as ModelCall.to_json() gives it. [] when none or unreadable."""
    try:
        entries = json.loads(_search_log_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get("call"), dict) and isinstance(entry.get("at"), str)]


def save_search_call(path: Path, call: "ModelCall") -> None:
    """Keep one AI search call (no question text or reply, the same fields a job keeps) in a
    short local log beside the provider file, so Recent model calls can list it; search is
    not a job and leaves no row of its own. Only the last SEARCH_CALLS_KEPT are kept."""
    entry = {"id": str(uuid.uuid4()), "at": datetime.now(timezone.utc).isoformat(), "call": call.to_json()}
    target = _search_log_path(path)
    with _search_log_lock:
        entries = [entry, *recent_search_calls(path)][:SEARCH_CALLS_KEPT]
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as pending:
            tmp = Path(pending.name)
            pending.write(json.dumps(entries).encode("utf-8"))
        try:
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)


def read_model_rules(path: Path, provider: Provider) -> dict[str, dict[str, str]]:
    rules_path = _rules_path(path, provider)
    try:
        payload = json.loads(rules_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(payload, dict):
        raise ValueError("Invalid saved model settings.")
    for key, rule in payload.items():
        if key not in RULE_KEYS or not isinstance(rule, dict):
            raise ValueError("Invalid saved model rule.")
        if set(rule) - {"model", "effort"} or not isinstance(rule.get("model"), str):
            raise ValueError("Invalid saved model rule.")
        if "effort" in rule and not isinstance(rule["effort"], str):
            raise ValueError("Invalid saved reasoning effort.")
    return payload


def save_model_rules(path: Path, provider: Provider, rules: dict[str, dict[str, str]]) -> None:
    path = _rules_path(path, provider)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        tmp = Path(pending.name)
        pending.write(json.dumps(rules).encode("utf-8"))
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def as_task(task_or_verb: str) -> Task:
    for task in TASKS:
        if task_or_verb == task:
            return task
    if task_or_verb in TASK_BY_VERB:
        return TASK_BY_VERB[task_or_verb]
    raise ValueError(f"Unknown model task: {task_or_verb}")


RuleSource = Literal["task", "group", "recommended"]


def rule_for(path: Path | None, provider: Provider, task: Task) -> tuple[dict[str, str], RuleSource]:
    """The saved rule that applies to `task`: its own, else its group's ("Read reports"
    for the four document tasks), else none (the recommended default applies)."""
    if path is None:
        return {}, "recommended"
    rules = read_model_rules(path, provider)
    if task in rules:
        return rules[task], "task"
    group = GROUP_OF[task]
    if group != task and group in rules:
        return rules[group], "group"
    return {}, "recommended"


def model_rule(path: Path | None, provider: Provider, task_or_verb: str) -> dict[str, str]:
    return rule_for(path, provider, as_task(task_or_verb))[0]


@dataclass(frozen=True)
class Choice:
    model: str
    effort: str | None


_VENDOR_WORDS = {"gpt", "claude", "codex", "latest", "preview"}


def _tokens(model_id: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", model_id.casefold()) if t]


def tier_of(model_id: str) -> str | None:
    """The model's tier word: "terra" in gpt-6.1-terra, "sonnet" in claude-sonnet-5-5."""
    words = [t for t in _tokens(model_id) if t.isalpha() and t not in _VENDOR_WORDS]
    return words[-1] if words else None


def version_of(model_id: str) -> tuple[int, ...]:
    """The numbers in the ID in order, so gpt-6.1-terra > gpt-6-terra > gpt-5.6-terra."""
    return tuple(int(t) for t in _tokens(model_id) if t.isdigit())


def is_tier_alias(model: str) -> bool:
    """A bare tier name ("sonnet"): the Claude CLI runs the newest model of that tier."""
    return model.isalpha() and model == model.casefold()


def satisfies(requested: str, actual: str) -> bool:
    """Whether the model that ran is the one asked for: the same ID, or for a tier alias a
    Claude model of that tier."""
    if actual == requested:
        return True
    return is_tier_alias(requested) and actual.startswith("claude-") and tier_of(actual) == requested


# The reasoning level of every kind of model call, always sent, so the level a call records is
# the one it asked for and never a default the provider picked. For the Claude API these equal
# the API's own defaults for the configured models (Sonnet 5: high, Haiku 5.5: medium).
TASK_EFFORT: dict[Provider, dict[Task, str]] = {
    "codex": {"classify": "low", "extract": "low", "translate": "low", "language_check": "low", "search": "low"},
    "claude": {"classify": "high", "extract": "high", "translate": "high", "language_check": "high",
               "search": "medium"},
    "claude_cli": {"classify": "medium", "extract": "medium", "translate": "medium",
                   "language_check": "medium", "search": "medium"},
}


@dataclass(frozen=True)
class Level:
    """The reasoning level to send (None: send none) and, only when that is not the level
    chosen for the call (saved, else declared), the chosen one."""
    effort: str | None
    wanted: str | None = None


def resolve_level(settings: "Settings", provider: Provider, task: Task, model: str,
                  saved: str | None = None) -> Level:
    """The chosen level if `model` offers it, else the highest offered one below it (else the
    lowest offered), so a replacement does not spend more than was chosen. No level when the
    model takes none, or is a Claude API model this version cannot place (the API rejects the
    field on a model without levels). A CLI model missing from the list is sent the chosen level."""
    from app.services import model_catalog  # imports this module

    chosen = saved or TASK_EFFORT[provider][task]
    if provider == "codex" and not saved:
        chosen = settings.codex_default_effort or chosen
    offered: tuple[str, ...] | None
    if provider == "claude":
        offered = model_catalog.claude_api_efforts(model) or ()
    else:
        options = (model_catalog.codex_models_cached() or []) if provider == "codex" else model_catalog.CLAUDE_CLI_MODELS
        offered = next((option.efforts for option in options if option.id == model), None)
    if offered is None or chosen in offered:
        return Level(chosen)
    if not offered:
        return Level(None, chosen)
    order = model_catalog.EFFORTS
    if chosen not in order:
        raise ValueError(f"Unknown reasoning level: {chosen}")
    below = [level for level in offered if order.index(level) < order.index(chosen)]
    return Level(max(below, key=order.index) if below else min(offered, key=order.index), chosen)


def recommended(settings: "Settings", provider: Provider, task: Task) -> Choice:
    """The suggested model and reasoning level per provider and task: the newest model in the
    tier of the configured one (CODEX_*_MODEL, CLAUDE_CLI_*_MODEL), so a new release is picked
    up without a settings change. Codex: from its model list, else the configured model.
    Claude CLI: the tier alias, which the CLI resolves to its newest model. Claude API: the
    configured model, unchanged (shared with deployed report reading)."""
    document = GROUP_OF[task] == "document"
    if provider == "codex":
        from app.services import model_catalog  # imports this module

        pinned = settings.codex_document_model if document else settings.codex_search_model
        best = model_catalog.newest_in_tier(model_catalog.codex_models_cached() or [], tier_of(pinned),
                                            image=document)
        model = best.id if best else pinned
        return Choice(model, resolve_level(settings, provider, task, model).effort)
    if provider == "claude_cli":
        pinned = settings.claude_cli_document_model if document else settings.claude_cli_search_model
        model = tier_of(pinned) or pinned
        return Choice(model, resolve_level(settings, provider, task, model).effort)
    model = settings.anthropic_model if document else settings.anthropic_search_model
    return Choice(model, resolve_level(settings, provider, task, model).effort)


@dataclass(frozen=True)
class Route:
    """Where one model call goes, resolved once per request: the provider, the model and
    reasoning level it sends (effort None: sends none), and whether they come from the task's
    own rule, its group's rule or the recommendation. `wanted_effort` is the level chosen for
    the call, only when the model does not offer it (Level)."""
    provider: Provider
    task: Task
    model: str
    effort: str | None
    source: RuleSource
    wanted_effort: str | None = None


class NoProviderSelected(LookupError):
    pass


def route(task: Task, settings: "Settings | None" = None, *, call_model: str | None = None) -> Route:
    """`call_model` is the model the call site names; the Claude API uses it when no rule is
    saved, so a deployment without the picker keeps its model. Raises NoProviderSelected
    before a choice exists, and ValueError/OSError when the saved rules cannot be read; never
    falls back to another provider."""
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    provider = settings.model_provider
    if provider is None:
        raise NoProviderSelected("Choose a provider in Admin > Model provider before reading reports.")
    rule, source = rule_for(settings.local_model_provider_file, provider, task)
    if rule:
        model, saved = rule["model"], rule.get("effort")  # an old rule may name no level
    else:
        model, saved = recommended(settings, provider, task).model, None
        if provider == "claude" and call_model:
            model = call_model
    if provider == "claude" and settings.local_model_provider_file is None:
        # Keep the production API request at its original model default.
        return Route(provider, task, model, None, source)
    level = resolve_level(settings, provider, task, model, saved)
    return Route(provider, task, model, level.effort, source, level.wanted)


# ---- what each model call actually used ----------------------------------------------


@dataclass(frozen=True)
class ModelCall:
    """One completed model call: the route chosen when it was sent (provider, task, the
    requested model and level, where the choice came from) and the model the response itself
    named. `actual_model` is None when the response did not name one ("Unknown"); it is never
    filled in from settings, a saved rule or an alias.

    Token counts come from the provider's structured usage for this call, None when it
    reported none: `input_tokens` is all input, cached included; `cached_input_tokens` is the
    part of it read from cache. `duration_ms` is the time the app measured around the call.
    `outcome` is "succeeded" or "failed" (a failed call still made a request); an AI search
    call that answered but whose answer was not used is kept as "fallback". `retries` is
    how many times the client retried, None when unknown; `request_id` is the provider's
    opaque ID for the request or session. No prompt, content or credential is kept."""
    provider: Provider
    task: Task
    requested_model: str
    effort: str | None
    source: RuleSource
    actual_model: str | None
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    duration_ms: int | None = None
    outcome: str = "succeeded"
    retries: int | None = None
    request_id: str | None = None
    # UTC instant when this call finished, independent of the surrounding job.
    completed_at: str | None = None
    # The level chosen for the call when the model does not offer it; `effort` is what was sent.
    wanted_effort: str | None = None

    def to_json(self) -> dict[str, str | int | None]:
        return asdict(self)


_calls: ContextVar[list[ModelCall] | None] = ContextVar("model_calls", default=None)


@contextmanager
def recording_calls() -> Iterator[list[ModelCall]]:
    """Collect the model calls made inside the block (one job), in order."""
    calls: list[ModelCall] = []
    token = _calls.set(calls)
    try:
        yield calls
    finally:
        _calls.reset(token)


def note_call(call: ModelCall) -> None:
    calls = _calls.get()
    if calls is not None:
        calls.append(call)


def recorded_calls() -> list[ModelCall]:
    return list(_calls.get() or [])


def actual_model_of(task: Task, calls: list[ModelCall]) -> str | None:
    """The model the last `task` call reported, or None when it named none or there was none."""
    matching = [call for call in calls if call.task == task]
    return matching[-1].actual_model if matching else None
