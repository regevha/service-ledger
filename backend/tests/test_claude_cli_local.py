"""The Claude Code CLI adapter and its status check, with the CLI faked: synthetic data, no calls."""
import json
from types import SimpleNamespace

import pytest

from app.services import claude_cli_local, model_provider

SCHEMA = {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]}
ROUTE_SETTINGS = {
    "ANTHROPIC_API_KEY": "dummy-server-key",
    "ANTHROPIC_AUTH_TOKEN": "dummy-token",
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
    "ANTHROPIC_BEDROCK_BASE_URL": "http://127.0.0.1:9",
    "CLAUDE_CODE_USE_BEDROCK": "1",
    "CLAUDE_CODE_USE_VERTEX": "1",
    "CLAUDE_CODE_OAUTH_TOKEN": "dummy-oauth",
    "CLAUDE_CODE_API_KEY_HELPER_TTL_MS": "1",
}


def request():
    return {
        "system": [{"type": "text", "text": "Synthetic system text", "cache_control": {"type": "ephemeral"}}],
        "tools": [{"name": "record", "input_schema": SCHEMA}],
        "messages": [{"role": "user", "content": [
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "JVBERi0="},
             "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "Read this synthetic page"},
        ]}],
    }


_SAME = object()


def cli_output(model="claude-haiku-5-5", output=None, is_error=False, *, init_model=_SAME,
               assistant_model=_SAME, api_key_source="none", served_by_anthropic=True):
    """What the CLI prints; `model` sets both the start-up (init) model and the reply's model,
    `init_model` / `assistant_model` set one alone (None leaves it out)."""
    init_model = model if init_model is _SAME else init_model
    assistant_model = model if assistant_model is _SAME else assistant_model
    # The init fields are the ones the real CLI prints (checked against claude 2.1.351).
    init = {"type": "system", "subtype": "init", "tools": ["StructuredOutput"],
            "apiKeySource": api_key_source, "served_by_anthropic": served_by_anthropic}
    if init_model is not None:
        init["model"] = init_model
    assistant = {"type": "assistant", "message": {"content": []}}
    if assistant_model is not None:
        assistant["message"]["model"] = assistant_model
    events = [
        init,
        assistant,
        {"type": "result", "subtype": "success", "is_error": is_error,
         "structured_output": {"value": "example"} if output is None else output},
    ]
    return "\n".join(json.dumps(event) for event in events) + "\n"


@pytest.fixture
def cli(monkeypatch):
    """A fake `claude` program; `cli.reply` sets what it prints, `cli.calls` records each run."""
    monkeypatch.setattr(claude_cli_local, "claude_cli_executable", lambda: "claude.exe")
    # Dummy values only: each would move the CLI off its own stored sign-in.
    for name, value in ROUTE_SETTINGS.items():
        monkeypatch.setenv(name, value)
    state = SimpleNamespace(calls=[], reply=SimpleNamespace(returncode=0, stdout=cli_output(), stderr=""))

    def run(command, **kwargs):
        state.calls.append(SimpleNamespace(command=command, **kwargs))
        return state.reply

    monkeypatch.setattr(claude_cli_local.subprocess, "run", run)
    return state


def test_sends_the_document_unchanged_with_no_tools_or_user_settings(cli):
    response = claude_cli_local.call_claude_cli(request(), timeout=5, model="claude-haiku-5-5", effort="low")
    assert response.content[0].input == {"value": "example"}
    call = cli.calls[0]
    command = call.command
    assert command[0] == "claude.exe"
    assert command[command.index("--tools") + 1] == ""
    assert command[command.index("--setting-sources") + 1] == ""
    for flag in ("-p", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
        assert flag in command
    assert command[command.index("--permission-prompts") + 1] == "none"
    assert command[command.index("--model") + 1] == "claude-haiku-5-5"
    assert command[command.index("--effort") + 1] == "low"
    assert json.loads(command[command.index("--json-schema") + 1]) == SCHEMA
    assert "Synthetic system text" in command[command.index("--system-prompt") + 1]
    message = json.loads(call.input)
    content = message["message"]["content"]
    assert content[0] == {"type": "document", "source": {
        "type": "base64", "media_type": "application/pdf", "data": "JVBERi0="}}
    assert content[1]["text"] == "Read this synthetic page"
    assert not set(ROUTE_SETTINGS) & set(call.env)
    assert "PATH" in call.env or "Path" in call.env
    assert call.cwd and "serviceledger-claude-cli-" in call.cwd


@pytest.mark.parametrize(("source", "served"), [
    ("ANTHROPIC_API_KEY", True), ("apiKeyHelper", True), ("none", False), (None, True),
])
def test_a_call_routed_off_the_cli_sign_in_is_discarded_and_said_to_have_been_made(cli, source, served):
    # What a policy or settings file could still change after the environment is cleaned. The
    # check runs after the call, so the error must not claim the call was prevented.
    cli.reply = SimpleNamespace(returncode=0, stderr="", stdout=cli_output(
        api_key_source=source, served_by_anthropic=served))
    with pytest.raises(RuntimeError, match="result was discarded, but the call was already made"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-haiku-5-5")


def test_a_successful_reply_that_names_no_model_reports_none(cli):
    cli.reply = SimpleNamespace(returncode=0, stdout=cli_output(model=None), stderr="")
    response = claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="sonnet")
    assert response.model is None
    assert response.content[0].input == {"value": "example"}


def test_a_model_named_only_at_start_up_is_not_the_model_that_answered(cli):
    cli.reply = SimpleNamespace(returncode=0, stderr="", stdout=cli_output(
        init_model="claude-sonnet-5-5", assistant_model=None))
    response = claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="sonnet")
    assert response.model is None


def test_the_reply_decides_when_start_up_names_another_model(cli):
    cli.reply = SimpleNamespace(returncode=0, stderr="", stdout=cli_output(
        init_model="claude-haiku-5-5", assistant_model="claude-sonnet-5-5"))
    assert claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="sonnet").model == "claude-sonnet-5-5"
    # And a reply from another tier fails, whatever start-up said.
    cli.reply = SimpleNamespace(returncode=0, stderr="", stdout=cli_output(
        init_model="claude-sonnet-5-5", assistant_model="claude-haiku-5-5"))
    with pytest.raises(RuntimeError, match="different model"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="sonnet")


def test_a_model_without_levels_gets_no_effort_flag(cli):
    claude_cli_local.call_claude_cli(request(), timeout=5, effort=None, model="claude-haiku-5-5")
    assert "--effort" not in cli.calls[0].command


def test_an_error_result_fails_even_when_its_subtype_says_success(cli):
    cli.reply = SimpleNamespace(returncode=0, stdout=cli_output(is_error=True), stderr="")
    with pytest.raises(RuntimeError, match="did not complete"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-haiku-5-5")


def test_an_unknown_model_fails_without_falling_back(cli):
    cli.reply = SimpleNamespace(returncode=1, stdout=cli_output(model="claude-nonexistent-9", is_error=True),
                                stderr='[claude-code:unrecognized_model] {"model":"claude-nonexistent-9"}')
    with pytest.raises(RuntimeError, match="does not offer the selected model"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-nonexistent-9")
    assert len(cli.calls) == 1


@pytest.mark.parametrize("ran", [{"model": "claude-sonnet-5-5"},
                                 {"init_model": None, "assistant_model": "claude-sonnet-5-5"}])
def test_a_different_model_than_requested_fails(cli, ran):
    cli.reply = SimpleNamespace(returncode=0, stdout=cli_output(**ran), stderr="")
    with pytest.raises(RuntimeError, match="different model"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-haiku-5-5")


def test_a_tier_alias_runs_the_newest_model_of_that_tier_and_reports_its_full_id(cli):
    cli.reply = SimpleNamespace(returncode=0, stdout=cli_output(model="claude-sonnet-5-5"), stderr="")
    response = claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="sonnet")
    assert cli.calls[0].command[cli.calls[0].command.index("--model") + 1] == "sonnet"
    assert response.model == "claude-sonnet-5-5"


@pytest.mark.parametrize("ran", ["claude-haiku-5-5", "claude-opus-sonnet-6"])
def test_a_tier_alias_fails_on_another_tier_or_a_premium_model(cli, ran):
    cli.reply = SimpleNamespace(returncode=0, stdout=cli_output(model=ran), stderr="")
    with pytest.raises(RuntimeError, match="different model"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="sonnet")


@pytest.mark.parametrize("valid_fields", [True, False])
def test_failed_cli_preserves_structured_usage_without_response_content(cli, valid_fields):
    events = [json.loads(line) for line in cli_output(
        assistant_model=None, output={"value": "fictional-marker"} if valid_fields else {},
        is_error=valid_fields).splitlines()]
    events[-1].update(session_id="test-session", usage={"input_tokens": 8, "cache_read_input_tokens": 0,
                                                       "cache_creation_input_tokens": 2, "output_tokens": 3})
    cli.reply = SimpleNamespace(returncode=0, stdout="\n".join(map(json.dumps, events)), stderr="")
    with pytest.raises(RuntimeError) as err:
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-haiku-5-5")
    meta = err.value.response
    assert (meta.request_id, meta.model) == ("test-session", None)  # init is not the actual model
    assert (meta.usage.input_tokens, meta.usage.cache_read_input_tokens, meta.usage.output_tokens) == (8, 0, 3)
    assert not hasattr(meta, "content")
    assert "fictional-marker" not in str(err.value)


MAIN_USAGE = {"input_tokens": 2, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 2401, "output_tokens": 428}


def model_total(input_tokens, output_tokens, **cache):
    return {"inputTokens": input_tokens, "outputTokens": output_tokens, "maxOutputTokens": 128000, **cache}


def usage_of(cli, *, is_error=False, **result):
    """The usage the adapter reports, kept on the error when the call failed."""
    events = [json.loads(line) for line in cli_output(model="claude-sonnet-5-5", is_error=is_error).splitlines()]
    events[-1].update(result)
    cli.reply = SimpleNamespace(returncode=0, stdout="\n".join(map(json.dumps, events)), stderr="")
    try:
        response = claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-sonnet-5-5")
    except model_provider.LocalCallError as exc:
        assert is_error
        response = exc.response
    assert response.model == "claude-sonnet-5-5"  # a helper model in the totals is not the one that answered
    u = response.usage
    return u.input_tokens, u.cache_read_input_tokens, u.cache_creation_input_tokens, u.output_tokens


@pytest.mark.parametrize("is_error", [False, True])
def test_usage_is_the_whole_run_including_requests_to_another_model(cli, is_error):
    assert usage_of(cli, is_error=is_error, usage=MAIN_USAGE, modelUsage={
        "claude-haiku-5-5": model_total(1944, 18, cacheReadInputTokens=5, cacheCreationInputTokens=0),
        "claude-sonnet-5-5": model_total(2, 428, cacheReadInputTokens=0, cacheCreationInputTokens=2401),
    }) == (1946, 5, 2401, 446)


def test_cache_counts_the_totals_do_not_report_stay_unknown(cli):
    assert usage_of(cli, usage=MAIN_USAGE, modelUsage={"claude-sonnet-5-5": model_total(7, 0)}) == (7, None, None, 0)


@pytest.mark.parametrize("totals", [
    None, {}, [], "text", {"claude-sonnet-5-5": None}, {"claude-sonnet-5-5": {}},
    {"claude-sonnet-5-5": model_total(True, 1)}, {"claude-sonnet-5-5": model_total(-1, 1)},
    {"claude-sonnet-5-5": model_total(1, 1, cacheReadInputTokens="5")},
    # One model's counts are missing: no partial total.
    {"claude-sonnet-5-5": model_total(9000, 900), "claude-haiku-5-5": {"inputTokens": 5}},
])
def test_unusable_totals_keep_the_usage_as_reported(cli, totals):
    assert usage_of(cli, usage=MAIN_USAGE, modelUsage=totals) == (2, 0, 2401, 428)


def test_no_usage_at_all_stays_unknown(cli):
    assert usage_of(cli) == (None, None, None, None)


def test_a_result_missing_required_fields_fails(cli):
    cli.reply = SimpleNamespace(returncode=0, stdout=cli_output(output={}), stderr="")
    with pytest.raises(RuntimeError, match="incomplete"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-haiku-5-5")


def test_a_cli_that_cannot_be_found_or_started_fails(cli, monkeypatch):
    def fail(command, **kwargs):
        raise OSError("not startable")

    monkeypatch.setattr(claude_cli_local.subprocess, "run", fail)
    with pytest.raises(RuntimeError, match="Could not start"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-haiku-5-5")
    monkeypatch.setattr(claude_cli_local, "claude_cli_executable", lambda: None)
    with pytest.raises(RuntimeError, match="not found"):
        claude_cli_local.call_claude_cli(request(), timeout=5, effort="low", model="claude-haiku-5-5")


@pytest.mark.parametrize(("stdout", "expected"), [
    ('{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "firstParty",'
     ' "email": "someone@example.invalid"}', "ready"),
    ('{"loggedIn": true, "authMethod": "console", "apiProvider": "firstParty"}', "not_subscription"),
    ('{"loggedIn": true, "authMethod": "apiKey"}', "not_subscription"),
    ('{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "bedrock"}', "not_subscription"),
    ('{"loggedIn": true}', "not_subscription"),
    ('{"loggedIn": false}', "sign_in_needed"),
    ("not json", "unavailable"),
    ("{}", "unavailable"),
])
def test_status_is_ready_only_for_a_claude_subscription_sign_in(monkeypatch, stdout, expected):
    monkeypatch.setattr(model_provider, "claude_cli_executable", lambda: "claude.exe")
    for name, value in ROUTE_SETTINGS.items():
        monkeypatch.setenv(name, value)
    seen = []

    def run(command, **kwargs):
        seen.append((command, kwargs["env"]))
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(model_provider.subprocess, "run", run)
    assert model_provider.claude_cli_status() == expected
    assert seen[0][0] == ["claude.exe", "auth", "status", "--json"]
    assert not set(ROUTE_SETTINGS) & set(seen[0][1])


def test_status_without_a_cli_or_when_it_hangs(monkeypatch):
    monkeypatch.setattr(model_provider, "claude_cli_executable", lambda: None)
    assert model_provider.claude_cli_status() == "missing"
    monkeypatch.setattr(model_provider, "claude_cli_executable", lambda: "claude.exe")

    def hang(command, **kwargs):
        raise model_provider.subprocess.TimeoutExpired(command, 8)

    monkeypatch.setattr(model_provider.subprocess, "run", hang)
    assert model_provider.claude_cli_status() == "unavailable"


def test_finder_never_returns_the_npm_launcher_script(tmp_path, monkeypatch):
    from app import config
    from app.config import Settings

    launcher = tmp_path / "claude.cmd"
    launcher.write_text("@node cli.js %*")
    monkeypatch.setattr(config, "get_settings", lambda: Settings(claude_cli_executable=None))
    monkeypatch.setattr(model_provider.shutil, "which", lambda name: str(launcher) if name == "claude" else None)
    assert model_provider.claude_cli_executable() is None
    native = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "bin"
    native.mkdir(parents=True)
    (native / "claude.exe").write_bytes(b"")
    assert model_provider.claude_cli_executable() == str(native / "claude.exe")
    monkeypatch.setattr(model_provider.shutil, "which", lambda name: "/usr/local/bin/claude" if name == "claude" else None)
    assert model_provider.claude_cli_executable() == "/usr/local/bin/claude"
