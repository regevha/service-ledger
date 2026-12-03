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
    monkeypatch.setattr(router, "which", lambda _: "installed")
    probe = Mock(return_value="ready")
    monkeypatch.setattr(model_provider, "codex_status", probe)
    app = FastAPI()
    app.include_router(router.router)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as client:
        url = "/admin/model-provider"
        first = client.get(url).json()
        assert first == {"enabled": True, "selected": None, "codex": "ready",
                         "claude_cli": True, "claude": "needs_key"}
        assert client.put(url, json={"provider": "codex"},
                          headers={"Origin": "https://elsewhere.invalid"}).status_code == 404
        assert client.put(url, json={"provider": "claude_cli"}).status_code == 422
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

    settings = Settings(local_model_provider_file=tmp_path / "provider")
    monkeypatch.setattr(claude_client, "settings", settings)
    monkeypatch.setattr(claude_client, "Anthropic", Mock())
    assert settings.model_calls_enabled
    with pytest.raises(claude_client.LiveClaudeError, match="Choose a provider"):
        claude_client.get_client()
    claude_client.Anthropic.assert_not_called()


def test_codex_probe_discards_output(monkeypatch):
    monkeypatch.setattr(model_provider.shutil, "which", lambda _: "codex.exe")
    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(model_provider.subprocess, "run", run)
    assert model_provider.codex_status() == "ready"
    opts = run.call_args.kwargs
    assert opts["stdout"] == opts["stderr"] == model_provider.subprocess.DEVNULL
    assert run.call_args.args[0] == ["codex.exe", "login", "status"]
