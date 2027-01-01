from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.routers import model_provider as router
from app.services import claude_client, model_provider


def test_local_selection_and_no_remote_changes(tmp_path, monkeypatch):
    path = tmp_path / "provider"
    settings = Settings(local_model_provider_file=path, anthropic_api_key="")
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    monkeypatch.setattr(model_provider, "claude_cli_status", lambda: "sign_in_needed")
    probe = Mock(return_value="ready")
    monkeypatch.setattr(model_provider, "codex_status", probe)
    app = FastAPI()
    app.include_router(router.router)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as client:
        url = "/admin/model-provider"
        first = client.get(url).json()
        assert first == {"enabled": True, "dispatch_enabled": False, "selected": None, "codex": "ready",
                         "claude_cli": "sign_in_needed", "claude": "needs_key"}
        assert client.put(url, json={"provider": "codex"},
                          headers={"Origin": "https://elsewhere.invalid"}).status_code == 404
        for headers in (
            {"Host": "attacker.example"},
            {"X-Forwarded-For": "127.0.0.1"},
            {"Forwarded": "for=127.0.0.1"},
            {"Origin": "file://127.0.0.1"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            assert client.put(url, json={"provider": "codex"}, headers=headers).status_code == 404
        assert client.put(url, json={"provider": "claude_code"}).status_code == 422
        assert client.put(url, json={"provider": "claude_cli"}).status_code == 409
        assert client.put(url, json={"provider": "claude"}).status_code == 409
        assert not path.exists()
        assert client.put(url, json={"provider": "codex"}).json()["selected"] == "codex"
        assert settings.model_provider == "codex"
        assert path.read_text() == "codex"
        probe.return_value = "missing"
        status = client.get(url).json()
        assert status["codex"] == "missing"
        assert status["selected"] == "codex"
        assert client.put(url, json={"provider": "codex"}).status_code == 409
    with TestClient(app, base_url="http://127.0.0.1", client=("192.0.2.1", 5000)) as remote:
        assert remote.get(url).json()["enabled"] is False
        assert remote.put(url, json={"provider": "codex"}).status_code == 404


def test_no_selection_never_defaults_to_claude(tmp_path, monkeypatch):
    import pytest

    settings = Settings(local_model_provider_file=tmp_path / "provider", local_model_live_calls=True)
    monkeypatch.setattr(claude_client, "settings", settings)
    monkeypatch.setattr(claude_client, "Anthropic", Mock())
    assert settings.model_calls_enabled
    with pytest.raises(claude_client.LiveClaudeError, match="Choose a provider"):
        claude_client.call_claude_tool(
            make_client=claude_client.get_client, request_kwargs={"model": "claude-sonnet-5"},
            error_cls=claude_client.LiveClaudeError, logger=claude_client.logging.getLogger(__name__),
            attachment_path="", verb="extract", gerund="extracting", noun="extraction")
    claude_client.Anthropic.assert_not_called()


def _find_on_path(monkeypatch, **programs):
    """PATH search that knows only `programs` (name -> path); no CODEX_EXECUTABLE."""
    from app import config

    monkeypatch.setattr(config, "get_settings", lambda: Settings(codex_executable=None))
    monkeypatch.setattr(model_provider.shutil, "which", lambda name: programs.get(name))


def test_codex_found_on_path_as_a_program(monkeypatch):
    _find_on_path(monkeypatch, codex="/usr/local/bin/codex")
    assert model_provider.codex_executable() == "/usr/local/bin/codex"


def test_codex_found_under_the_winget_file_name(monkeypatch):
    # winget installs codex-x86_64-pc-windows-msvc.exe and adds no `codex` alias.
    winget = r"C:\WinGet\Packages\OpenAI.Codex\codex-x86_64-pc-windows-msvc.EXE"
    _find_on_path(monkeypatch, **{"codex-x86_64-pc-windows-msvc": winget})
    assert model_provider.codex_executable() == winget


def test_codex_found_behind_the_npm_launcher(tmp_path, monkeypatch):
    launcher = tmp_path / "codex.CMD"
    launcher.write_text("@node codex.js %*")
    native = tmp_path / "node_modules" / "@openai" / "codex" / "vendor" / "x86_64-pc-windows-msvc" / "codex"
    native.mkdir(parents=True)
    (native / "codex-command-runner.exe").write_bytes(b"")
    (native / "codex.exe").write_bytes(b"")
    _find_on_path(monkeypatch, codex=str(launcher))
    assert model_provider.codex_executable() == str(native / "codex.exe")


def test_codex_launcher_script_alone_is_not_reported_ready(tmp_path, monkeypatch):
    # Before this fix the status said "ready" while report reading could not start it.
    launcher = tmp_path / "codex.cmd"
    launcher.write_text("@echo off")
    _find_on_path(monkeypatch, codex=str(launcher))
    run = Mock()
    monkeypatch.setattr(model_provider.subprocess, "run", run)
    assert model_provider.codex_executable() is None
    assert model_provider.codex_status() == "missing"
    run.assert_not_called()


def test_configured_codex_path_wins(tmp_path, monkeypatch):
    from app import config

    program = tmp_path / "codex-custom.exe"
    program.write_bytes(b"")
    monkeypatch.setattr(model_provider.shutil, "which", lambda name: "/elsewhere/codex")
    monkeypatch.setattr(config, "get_settings", lambda: Settings(codex_executable=program))
    assert model_provider.codex_executable() == str(program)
    monkeypatch.setattr(config, "get_settings", lambda: Settings(codex_executable=tmp_path / "gone.exe"))
    assert model_provider.codex_executable() is None


def test_report_reading_starts_the_program_the_status_found(monkeypatch):
    import pytest

    from app.services import codex_local

    winget = r"C:\WinGet\codex-x86_64-pc-windows-msvc.exe"
    _find_on_path(monkeypatch, **{"codex-x86_64-pc-windows-msvc": winget})
    started = []

    def run(command, **kwargs):
        started.append(command[0])
        raise OSError("stop before any model call")

    monkeypatch.setattr(codex_local.subprocess, "run", run)
    request = {"tools": [{"input_schema": {}}], "messages": [{"content": "Synthetic"}]}
    with pytest.raises(RuntimeError, match="Could not start Codex"):
        codex_local.call_codex(request, timeout=5, effort="low")
    assert started == [winget]

    _find_on_path(monkeypatch)
    with pytest.raises(RuntimeError, match="not found"):
        codex_local.call_codex(request, timeout=5, effort="low")
    assert started == [winget]


def test_codex_probe_discards_output(monkeypatch):
    _find_on_path(monkeypatch, codex="codex.exe")
    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(model_provider.subprocess, "run", run)
    assert model_provider.codex_status() == "ready"
    opts = run.call_args.kwargs
    assert opts["stdout"] == opts["stderr"] == model_provider.subprocess.DEVNULL
    assert run.call_args.args[0] == ["codex.exe", "login", "status"]



def test_configuring_picker_does_not_probe_api_or_enable_dispatch(tmp_path, monkeypatch):
    import pytest

    path = tmp_path / "provider"
    settings = Settings(local_model_provider_file=path, anthropic_api_key="dummy-local-key")
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    monkeypatch.setattr(claude_client, "settings", settings)
    monkeypatch.setattr(model_provider, "codex_status", lambda: "missing")
    monkeypatch.setattr(model_provider, "claude_cli_status", lambda: "missing")
    probe = Mock(side_effect=AssertionError("No live API contact during a preview"))
    monkeypatch.setattr(model_provider, "claude_status", probe)
    monkeypatch.setattr(router.model_catalog, "claude_models", probe)
    app = FastAPI()
    app.include_router(router.router)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as client:
        url = "/admin/model-provider"
        assert client.get(url).json()["claude"] == "configured"
        assert client.put(url, json={"provider": "claude"}).json()["dispatch_enabled"] is False
        assert client.get(f"{url}/claude/models").json()["models"] is None
    assert settings.model_provider == "claude" and not settings.model_calls_enabled
    with pytest.raises(claude_client.LiveClaudeError, match="Live model calls are off"):
        claude_client.call_claude_tool(
            make_client=probe, request_kwargs={"model": "claude-sonnet-5"},
            error_cls=claude_client.LiveClaudeError, logger=claude_client.logging.getLogger(__name__),
            attachment_path="", verb="extract", gerund="extracting", noun="extraction")
    probe.assert_not_called()


def test_child_cli_does_not_inherit_application_credentials(monkeypatch):
    names = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AZURE_OPENAI_API_KEY",
             "DATABASE_URL", "HTTP_PROXY", "CLAUDE_CODE_USE_BEDROCK", "NODE_OPTIONS")
    for name in names:
        monkeypatch.setenv(name, "synthetic-not-a-real-secret")
    env = model_provider.cli_environment()
    assert not set(names).intersection(env)
    assert any(key.upper() == "PATH" for key in env)


def test_legacy_flag_and_relative_picker_are_rejected():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="USE_LOCAL_CODEX is obsolete"):
        Settings(use_local_codex=True)
    with pytest.raises(ValidationError, match="must be absolute"):
        Settings(local_model_provider_file="relative/provider")
    assert Settings().model_provider == "claude"


def test_live_mode_contract_and_poller_waiting(client, monkeypatch, tmp_path):
    from app import email_poller
    from app.config import get_settings
    settings = get_settings()
    wait = Mock()
    monkeypatch.setattr(email_poller, "_wait_for_receipt_details", wait)
    for path, production, local, expected in (
        (None, False, True, False), (None, True, False, True),
        (tmp_path / "provider", False, True, True),
        (tmp_path / "provider", True, False, False),
    ):
        monkeypatch.setattr(settings, "local_model_provider_file", path)
        monkeypatch.setattr(settings, "use_live_claude", production)
        monkeypatch.setattr(settings, "local_model_live_calls", local)
        wait.reset_mock()
        assert client.get("/config").json()["live_claude"] is expected
        email_poller._send_replies(settings)
        assert wait.called is expected
