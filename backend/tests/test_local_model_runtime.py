import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from PIL import Image

from app.services import codex_local, model_catalog


@pytest.fixture(autouse=True)
def codex_installed(monkeypatch):
    monkeypatch.setattr(codex_local, "codex_executable", lambda: "codex")


@pytest.mark.parametrize("suffix", ["PNG", "PDF"])
def test_codex_sends_rendered_page_and_cleans_up(monkeypatch, suffix):
    image = io.BytesIO()
    Image.new("RGB", (20, 30), "white").save(image, format=suffix)
    seen = []

    def run(command, **kwargs):
        page = Path(command[command.index("--image") + 1])
        assert page.is_file()
        with Image.open(page) as rendered:
            assert rendered.format == "PNG"
            assert rendered.width >= 20
            assert rendered.height >= 30
        assert '"medium"' in command[command.index("-c") + 1]
        assert "Test system instruction" in kwargs["input"]
        assert "Read this synthetic page" in kwargs["input"]
        seen.append(page)
        Path(command[command.index("--output-last-message") + 1]).write_text(
            json.dumps({"result": '{"value":"example"}'}), encoding="utf-8",
        )
        return SimpleNamespace(returncode=0, stderr="model: gpt-6-luna", stdout="")

    monkeypatch.setattr(codex_local.subprocess, "run", run)
    request = {
        "system": "Test system instruction",
        "tools": [{"input_schema": {"required": ["value"]}}],
        "messages": [
            {"content": "Read this synthetic page"},
            {"content": [{
                "type": "document" if suffix == "PDF" else "image",
                "source": {
                    "media_type": "application/pdf" if suffix == "PDF" else "image/png",
                    "data": base64.b64encode(image.getvalue()).decode(),
                },
            }]},
        ],
    }
    response = codex_local.call_codex(request, timeout=5, model="gpt-6-luna", effort="medium")
    assert response.content[0].input == {"value": "example"}
    # The start-up banner is not tied to the reply, so the model that answered stays unknown.
    assert response.model is None
    assert not seen[0].exists()


# The --json events as Codex 0.13x printed them in a real run (a synthetic one-line prompt).
CODEX_EVENTS = "\n".join(json.dumps(event) for event in [
    {"type": "thread.started", "thread_id": "01a28dc4-ecde-7591-97f6-fad0ed77069e"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "{\"result\":\"{}\"}"}},
    {"type": "turn.completed", "usage": {"input_tokens": 13605, "cached_input_tokens": 12000,
                                         "cache_write_input_tokens": 0, "output_tokens": 15,
                                         "reasoning_output_tokens": 0}},
]) + "\n"


@pytest.mark.parametrize(("stdout", "usage", "request_id"), [
    (CODEX_EVENTS, (13605, 12000, 15), "01a28dc4-ecde-7591-97f6-fad0ed77069e"),
    ("", (None, None, None), None),  # no events: unknown, not zero
    ("tokens used\n9,999\nnot json\n", (None, None, None), None),  # console text is never read
])
def test_codex_reads_structured_usage_from_its_json_events(monkeypatch, stdout, usage, request_id):
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        Path(command[command.index("--output-last-message") + 1]).write_text(
            json.dumps({"result": "{}"}), encoding="utf-8",
        )
        return SimpleNamespace(returncode=0, stderr="", stdout=stdout)

    monkeypatch.setattr(codex_local.subprocess, "run", run)
    response = codex_local.call_codex(
        {"tools": [{"input_schema": {}}], "messages": [{"content": "Synthetic"}]},
        timeout=5, model="gpt-6-luna", effort=None,
    )
    assert "--json" in commands[0]
    assert (response.usage.input_tokens, response.usage.cached_input_tokens,
            response.usage.output_tokens) == usage
    assert response.request_id == request_id


def test_codex_rejects_different_reported_model(monkeypatch):
    def run(command, **kwargs):
        Path(command[command.index("--output-last-message") + 1]).write_text(
            json.dumps({"result": "{}"}), encoding="utf-8",
        )
        return SimpleNamespace(returncode=0, stderr="model: gpt-6-sol", stdout="")

    monkeypatch.setattr(codex_local.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="different model"):
        codex_local.call_codex(
            {"tools": [{"input_schema": {}}], "messages": [{"content": "Synthetic"}]},
            timeout=5, model="gpt-6-luna", effort=None,
        )


@pytest.mark.parametrize("outcome", ["success", "partial", "malformed", "empty", "launch_failed", "not_installed"])
def test_codex_catalog_protocol(monkeypatch, outcome):
    monkeypatch.setattr(model_catalog, "codex_executable", lambda: None if outcome == "not_installed" else "codex")
    row = {"model": "gpt-6-luna", "displayName": "Luna", "inputModalities": ["text", "image"]}
    reply = {"id": 1, "result": {"data": [row, {"hidden": True}], "nextCursor": "more" if outcome == "partial" else None}}
    output = {"malformed": "invalid\n", "empty": ""}.get(outcome, json.dumps(reply) + "\n")
    stdin = io.StringIO()
    proc = MagicMock()
    proc.__enter__.return_value = SimpleNamespace(
        stdin=stdin, stdout=io.StringIO('{"method":"notification"}\n' + output),
        poll=lambda: None, kill=Mock(),
    )
    popen = Mock(return_value=proc)
    if outcome == "launch_failed":
        popen.side_effect = OSError("CLI could not start")
    monkeypatch.setattr(model_catalog.subprocess, "Popen", popen)

    result = model_catalog.codex_models()
    if outcome == "not_installed":
        popen.assert_not_called()
    if outcome == "success":
        assert result == [model_catalog.ModelOption("gpt-6-luna", "Luna", True, ())]
        assert popen.call_args.args[0] == ["codex", "app-server", "--listen", "stdio://"]
        sent = [json.loads(line) for line in stdin.getvalue().splitlines()]
        assert [item["method"] for item in sent] == ["initialize", "initialized", "model/list"]
        assert sent[-1]["params"]["includeHidden"] is False
    else:
        assert result is None
    if outcome not in {"not_installed", "launch_failed"}:
        proc.__enter__.return_value.kill.assert_called_once()


def test_claude_catalog_only_returns_active_models(monkeypatch):
    client = MagicMock()
    client.__enter__.return_value.models.list.return_value = [
        SimpleNamespace(lifecycle="active", model_dump=lambda: {"id": "haiku", "display_name": "Haiku"}),
        SimpleNamespace(lifecycle="deprecated"),
    ]
    factory = Mock(return_value=client)
    monkeypatch.setattr(model_catalog, "Anthropic", factory)
    assert model_catalog.claude_models("") is None
    factory.assert_not_called()
    assert model_catalog.claude_models("test-key") == [model_catalog.ModelOption("haiku", "Haiku", False, ())]
    client.__enter__.return_value.models.list.assert_called_once_with(limit=100)
    client.__enter__.return_value.models.list.side_effect = OSError("connection unavailable")
    assert model_catalog.claude_models("test-key") is None
