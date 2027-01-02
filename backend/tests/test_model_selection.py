from pathlib import Path

from app.services.model_catalog import claude_option, codex_option
from app.services.model_provider import model_rule, save_model_rules, save_provider


def test_codex_catalog_preserves_image_and_effort_metadata():
    model = codex_option({
        "model": "example", "displayName": "Example", "inputModalities": ["text", "image"],
        "supportedReasoningEfforts": [{"reasoningEffort": "low"}, {"reasoningEffort": "high"}],
    })
    assert model.image
    assert model.efforts == ("low", "high")


def test_claude_catalog_does_not_assume_undocumented_capabilities():
    assert not claude_option({"id": "example", "display_name": "Example"}).image
    model = claude_option({
        "id": "example", "display_name": "Example",
        "capabilities": {"image_input": {"supported": True}, "effort": {
            "low": {"supported": True}, "high": {"supported": False},
        }},
    })
    assert model.image
    assert model.efforts == ("low",)


def test_local_rules_do_not_change_selected_provider_or_leak_between_tasks(tmp_path: Path):
    path = tmp_path / "provider"
    save_provider(path, "codex")
    save_model_rules(path, "codex", {"document": {"model": "image-model", "effort": "low"}})
    save_model_rules(path, "claude", {"search": {"model": "text-model"}})
    assert path.read_text() == "codex"
    assert model_rule(path, "codex", "classify") == {"model": "image-model", "effort": "low"}
    assert model_rule(path, "codex", "translate") == {"model": "image-model", "effort": "low"}
    assert model_rule(path, "codex", "search") == {}
    assert model_rule(path, "claude", "search") == {"model": "text-model"}
    save_model_rules(path, "codex", {})
    assert model_rule(path, "codex", "classify") == {}



def test_model_settings_enforce_catalog_and_loopback(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.routers import model_provider as router
    from app.services.model_catalog import ModelOption

    settings = Settings(local_model_provider_file=tmp_path / "provider")
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    monkeypatch.setattr(router.model_provider, "codex_status", lambda: "ready")
    monkeypatch.setattr(router.model_catalog, "codex_models", lambda: [
        ModelOption("text", "Text model", False, ("low",)),
        ModelOption("vision", "Vision model", True, ("low", "medium")),
        ModelOption("gpt-6.2-astra", "Astra", True, ("low",)),
    ])
    app = FastAPI()
    app.include_router(router.router)
    url = "/admin/model-provider/codex/models"
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)) as client:
        assert [m["id"] for m in client.get(url).json()["models"]] == ["text", "vision"]
        assert client.put(url, json={"document": {"model": "gpt-6.2-astra"}}).status_code == 409
        assert client.put(url, json={"document": {"model": "text"}}).status_code == 409
        assert client.put(url, json={"search": {"model": "text", "effort": "high"}}).status_code == 409
        choice = {"document": {"model": "vision", "effort": "medium"},
                  "search": {"model": "text", "effort": "low"}}
        assert client.put(url, json=choice).status_code == 200

        def saved():
            return {key: rule for key, rule in client.get(url).json()["rules"].items() if rule}

        assert saved() == choice
        monkeypatch.setattr(router.model_catalog, "codex_models", lambda: [])
        assert saved() == choice
        assert client.put(url, json=choice).status_code == 409
    with TestClient(app, base_url="http://localhost", client=("192.0.2.1", 5000)) as remote:
        assert remote.get(url).status_code == 404
        assert remote.put(url, json={}).status_code == 404


def test_premium_models_are_never_eligible():
    from app.services.model_catalog import eligible_model

    assert eligible_model("gpt-6.2-sol")
    assert eligible_model("gpt-6-luna")
    assert eligible_model("claude-haiku-5-5")
    for premium in ("gpt-6-astra", "gpt-6.2-astra", "Claude-Fable-5", "claude-mythos-5", "claude-opus-5"):
        assert not eligible_model(premium)


def test_saved_rules_control_the_actual_provider_call(tmp_path, monkeypatch):
    import logging
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.config import Settings
    from app.services import claude_client, codex_local

    state = tmp_path / "provider"
    settings = Settings(local_model_provider_file=state, view_prompts=False, local_model_live_calls=True)
    monkeypatch.setattr(claude_client, "settings", settings)
    codex = Mock()
    monkeypatch.setattr(codex_local, "call_codex", codex)
    save_provider(state, "codex")
    save_model_rules(state, "codex", {"document": {"model": "gpt-6-luna", "effort": "low"}})
    save_model_rules(state, "claude", {"document": {"model": "claude-haiku-5-5", "effort": "low"}})
    args = dict(
        request_kwargs={"model": "default-for-test"}, error_cls=claude_client.LiveClaudeError,
        logger=logging.getLogger(__name__), attachment_path="",
        verb="classify", gerund="classifying", noun="classification",
    )

    claude_client.call_claude_tool(client=claude_client.get_client(), **args)
    assert codex.call_args.kwargs["model"] == "gpt-6-luna"
    assert codex.call_args.kwargs["effort"] == "low"

    save_provider(state, "claude")
    messages = Mock()
    messages.create.return_value = SimpleNamespace(usage=None)
    monkeypatch.setattr(claude_client, "_client", SimpleNamespace(messages=messages))
    monkeypatch.setattr(claude_client, "record_call", Mock())
    claude_client.call_claude_tool(client=claude_client.get_client(), **args)
    assert messages.create.call_args.kwargs["model"] == "claude-haiku-5-5"
    assert messages.create.call_args.kwargs["output_config"] == {"effort": "low"}
    assert codex.call_count == 1


def test_stale_premium_rule_fails_without_calling_any_provider(tmp_path, monkeypatch):
    import logging
    from unittest.mock import Mock

    import pytest

    from app.config import Settings
    from app.services import claude_client, codex_local

    state = tmp_path / "provider"
    save_provider(state, "codex")
    save_model_rules(state, "codex", {"document": {"model": "gpt-6.2-astra"}})
    monkeypatch.setattr(claude_client, "settings", Settings(local_model_provider_file=state, local_model_live_calls=True))
    codex = Mock()
    monkeypatch.setattr(codex_local, "call_codex", codex)
    with pytest.raises(claude_client.LiveClaudeError, match="not eligible"):
        claude_client.call_claude_tool(
            client=None, request_kwargs={}, error_cls=claude_client.LiveClaudeError,
            logger=logging.getLogger(__name__), attachment_path="",
            verb="classify", gerund="classifying", noun="classification",
        )
    codex.assert_not_called()
