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
    ])
    app = FastAPI()
    app.include_router(router.router)
    url = "/admin/model-provider/codex/models"
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)) as client:
        assert client.get(url).json()["models"][1]["image"]
        assert client.put(url, json={"document": {"model": "text"}}).status_code == 409
        assert client.put(url, json={"search": {"model": "text", "effort": "high"}}).status_code == 409
        choice = {"document": {"model": "vision", "effort": "medium"},
                  "search": {"model": "text", "effort": "low"}}
        assert client.put(url, json=choice).status_code == 200
        assert client.get(url).json()["rules"] == choice
        monkeypatch.setattr(router.model_catalog, "codex_models", lambda: [])
        assert client.get(url).json()["rules"] == choice
        assert client.put(url, json=choice).status_code == 409
    with TestClient(app, base_url="http://localhost", client=("192.0.2.1", 5000)) as remote:
        assert remote.get(url).status_code == 404
        assert remote.put(url, json={}).status_code == 404
