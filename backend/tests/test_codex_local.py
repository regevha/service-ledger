import json
from types import SimpleNamespace

import pytest

from app.services import codex_local
from app.services import claude_client


def request():
    return {"tools": [{"input_schema": {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]}}],
            "messages": [{"role": "user", "content": [{"type": "text", "text": "synthetic input"}]}]}


def test_codex_adapter_uses_structured_output_and_unwraps_result(monkeypatch):
    def run(command, **kwargs):
        assert "--ephemeral" in command and "--ignore-user-config" in command
        assert command[command.index("--model") + 1] == "gpt-6.1-terra"
        assert "synthetic input" in kwargs["input"]
        output = command[command.index("--output-last-message") + 1]
        with open(output, "w", encoding="utf-8") as f:
            json.dump({"result": json.dumps({"value": "example"})}, f)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(codex_local.subprocess, "run", run)
    assert codex_local.call_codex(request(), timeout=5, model="gpt-6.1-terra").content[0].input == {"value": "example"}


def test_codex_adapter_rejects_missing_required_fields(monkeypatch):
    def run(command, **kwargs):
        output = command[command.index("--output-last-message") + 1]
        with open(output, "w", encoding="utf-8") as f:
            json.dump({"result": "{}"}, f)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(codex_local.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="incomplete"):
        codex_local.call_codex(request(), timeout=5)


@pytest.mark.parametrize(("verb", "expected"), [("search", "gpt-6-luna"), ("classify", "gpt-6.1-terra")])
def test_codex_dispatch_selects_explicit_model(monkeypatch, verb, expected):
    calls = []
    monkeypatch.setattr(claude_client.settings, "use_local_codex", True)
    monkeypatch.setattr(claude_client.settings, "view_prompts", False)
    monkeypatch.setattr(codex_local, "call_codex", lambda request, **options: calls.append(options) or "ok")
    result = claude_client.call_claude_tool(
        client=None, request_kwargs={}, error_cls=RuntimeError, logger=None,
        attachment_path="", verb=verb, gerund=verb, noun=verb,
    )
    assert result == "ok"
    assert calls[0]["model"] == expected
