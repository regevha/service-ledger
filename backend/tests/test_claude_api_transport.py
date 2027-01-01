"""The direct Claude API path end to end, through the real Anthropic SDK and HTTP, against a
stub on localhost: a dummy key, a synthetic tool response, and no way out to any other host.
The other search tests replace the client object; this one keeps the SDK and its transport."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.config import get_settings
from app.services import claude_client
from app.services import report_query_model as m

QUESTION = "breakdowns of the Aria where the flow cell clogged since last summer"
TOOL_INPUT = {"instrument_model": "FACSAria III", "date_from": "2026-06-01", "text": "flow cell clogged",
              "not_supported": []}
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class _Stub(BaseHTTPRequestHandler):
    seen: list[dict] = []
    # "ok": a tool reply; "cut_off": a reply stopped at max_tokens; "error": HTTP 500.
    mode = "ok"

    def do_POST(self):  # noqa: N802 - http.server's name
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        # The SDK sends the key as x-api-key or, in some versions, as a Bearer token.
        bearer = (self.headers.get("authorization") or "").removeprefix("Bearer ")
        _Stub.seen.append({"path": self.path, "body": body,
                           "credentials": {v for v in (self.headers.get("x-api-key"), bearer) if v}})
        if _Stub.mode == "error":
            reply = json.dumps({"type": "error", "error": {"type": "api_error", "message": "stub"}}).encode()
            self.send_response(500)
            self.send_header("request-id", "req_stub_failed")
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)
            return
        reply = json.dumps({
            "id": "msg_stub", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "tool_use", "id": "toolu_stub", "name": body["tools"][0]["name"],
                         "input": TOOL_INPUT}],
            "stop_reason": "max_tokens" if _Stub.mode == "cut_off" else "tool_use", "stop_sequence": None,
            "usage": {"input_tokens": 7, "cache_read_input_tokens": 1200,
                      "cache_creation_input_tokens": 300, "output_tokens": 42},
        }).encode()
        self.send_response(200)
        self.send_header("request-id", "req_stub_opaque")
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass


@pytest.fixture
def loopback_only(monkeypatch):
    """Any connection or name lookup to a host other than loopback raises."""
    real_connect, real_lookup = socket.socket.connect, socket.getaddrinfo

    def connect(sock, address):
        if isinstance(address, tuple) and address[0] not in LOOPBACK:
            raise AssertionError(f"blocked an outside connection to {address[0]}")
        return real_connect(sock, address)

    def lookup(host, *args, **kwargs):
        if host not in LOOPBACK:
            raise AssertionError(f"blocked a lookup of {host}")
        return real_lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", lookup)


@pytest.fixture
def stub_api(monkeypatch, loopback_only):
    """The Claude API provider with a dummy key, its endpoint set to a stub on localhost."""
    _Stub.seen = []
    _Stub.mode = "ok"
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    settings = get_settings()
    for name, value in (("use_live_claude", True), ("search_model_enabled", True),
                        ("anthropic_api_key", "dummy-key-not-real"), ("local_model_provider_file", None),
                        ("use_local_codex", False), ("view_prompts", False)):
        monkeypatch.setattr(settings, name, value)
    # The SDK client is built once per process and reads the endpoint then.
    monkeypatch.setattr(claude_client, "_client", None)
    yield server
    server.shutdown()
    server.server_close()


def test_the_guard_blocks_an_outside_host(loopback_only):
    with pytest.raises(AssertionError, match="blocked"):
        socket.create_connection(("api.anthropic.com", 443), timeout=1)


def test_search_reaches_the_configured_endpoint_and_uses_its_tool_reply(client, stub_api):
    parsed = client.post("/reports/parse-search", json={"text": QUESTION}).json()

    [request] = _Stub.seen
    assert request["path"] == "/v1/messages"
    assert request["credentials"] == {"dummy-key-not-real"}  # the dummy key, and no other credential
    assert request["body"]["model"] == get_settings().anthropic_search_model
    assert "output_config" not in request["body"]
    assert request["body"]["tool_choice"] == {"type": "tool", "name": "set_report_filters"}
    assert QUESTION in request["body"]["messages"][0]["content"]
    # The stub's answer was used, not the rules' fallback.
    assert parsed["source"] == "ai"
    assert parsed["filters"]["report_type"] == "repair"  # from the rules
    assert parsed["filters"]["date_from"] == "2026-06-01"  # from the stub's tool input
    assert parsed["filters"]["q"] == "flow cell clogged"
    assert any(p["label"] == "Model: FACSAria III" for p in parsed["understood"])


def test_a_claude_api_call_records_its_structured_usage_retries_and_request_id(stub_api):
    import logging

    from app.services import model_provider
    from app.services.errors import LiveClaudeError

    request = {"model": "claude-sonnet-5-5", "max_tokens": 64,
               "tools": [{"name": "read_form", "input_schema": {"type": "object"}}],
               "messages": [{"role": "user", "content": "Synthetic form"}]}
    with model_provider.recording_calls() as calls:
        claude_client.call_claude_tool(client=claude_client.get_client(), request_kwargs=request,
                                       error_cls=LiveClaudeError, logger=logging.getLogger("test"),
                                       attachment_path="synthetic.pdf", verb="extract",
                                       gerund="extracting", noun="extraction")
    [call] = calls
    # Input is all of it: 7 uncached + 1200 read from cache + 300 written to cache.
    assert (call.input_tokens, call.cached_input_tokens, call.output_tokens) == (1507, 1200, 42)
    assert (call.outcome, call.retries, call.request_id) == ("succeeded", 0, "req_stub_opaque")
    assert call.actual_model == "claude-sonnet-5-5"
    assert isinstance(call.duration_ms, int)


@pytest.mark.parametrize(("mode", "outcome", "source", "tokens", "request_id"), [
    ("ok", "succeeded", "ai", (1507, 1200, 42), "req_stub_opaque"),
    ("cut_off", "fallback", "rules_fallback", (1507, 1200, 42), "req_stub_opaque"),  # answered, not used
    ("error", "failed", "rules_fallback", (None, None, None), "req_stub_failed"),
])
def test_each_ai_search_call_is_listed_in_recent_model_calls(
        client, stub_api, monkeypatch, tmp_path, mode, outcome, source, tokens, request_id):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services import model_provider

    state = tmp_path / "provider"
    model_provider.save_provider(state, "claude")
    monkeypatch.setattr(get_settings(), "local_model_provider_file", state)
    monkeypatch.setattr(get_settings(), "local_model_live_calls", True)
    _Stub.mode = mode
    assert client.post("/reports/parse-search", json={"text": QUESTION}).json()["source"] == source

    [kept] = model_provider.recent_search_calls(state)
    call = kept["call"]
    assert (call["provider"], call["task"], call["outcome"]) == ("claude", "search", outcome)
    assert (call["input_tokens"], call["cached_input_tokens"], call["output_tokens"]) == tokens
    assert call["request_id"] == request_id and isinstance(call["duration_ms"], int)
    assert QUESTION not in json.dumps(kept)  # the question itself is never kept
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)) as local:
        listed = [entry for entry in local.get("/admin/model-provider/recent-calls").json() if entry["kind"] == "search"]
    assert [(entry["status"], entry["attachment_id"]) for entry in listed] == [(outcome, None)]
    assert listed[0]["calls"][0]["output_tokens"] == tokens[2]


def test_without_search_switched_on_no_request_is_made(client, stub_api, monkeypatch):
    # The quiet case a stub check can hit by mistake: the rules answer and nothing is sent.
    monkeypatch.setattr(m.settings, "search_model_enabled", False)
    parsed = client.post("/reports/parse-search", json={"text": QUESTION}).json()
    assert parsed["source"] == "rules"
    assert _Stub.seen == []


def _send(task, model):
    import logging

    from app.services.errors import LiveClaudeError

    claude_client.call_claude_tool(
        make_client=claude_client.get_client, error_cls=LiveClaudeError, logger=logging.getLogger("test"),
        request_kwargs={"model": model, "max_tokens": 64,
                        "tools": [{"name": "read_form", "input_schema": {"type": "object"}}],
                        "messages": [{"role": "user", "content": "Synthetic form"}]},
        attachment_path="synthetic.pdf", verb=task, gerund=task, noun=task, task=task)
    return _Stub.seen[-1]["body"]


@pytest.mark.parametrize(("task", "effort"), [
    ("classify", "high"), ("extract", "high"), ("translate", "high"), ("language_check", "high"), ("search", "medium")])
def test_production_keeps_the_original_request_without_an_effort_override(stub_api, caplog, task, effort):
    from app.services import model_provider

    settings = get_settings()
    model = settings.anthropic_search_model if task == "search" else settings.anthropic_model
    with caplog.at_level("INFO"), model_provider.recording_calls() as calls:
        body = _send(task, model)
    assert body["model"] == model and "output_config" not in body
    assert (calls[0].requested_model, calls[0].effort, calls[0].wanted_effort) == (model, None, None)
    assert f"provider=claude task={task} model={model} effort=not sent source=recommended" in caplog.text


@pytest.mark.parametrize("model", ["claude-haiku-4-5-20251001", "our-deployment"])
def test_a_model_without_known_levels_is_sent_none_and_says_so(stub_api, caplog, model, monkeypatch, tmp_path):
    from app.services import model_provider

    state = tmp_path / "provider"
    model_provider.save_provider(state, "claude")
    monkeypatch.setattr(get_settings(), "local_model_provider_file", state)
    monkeypatch.setattr(get_settings(), "local_model_live_calls", True)
    with caplog.at_level("INFO"), model_provider.recording_calls() as calls:
        body = _send("extract", model)
    assert "output_config" not in body
    assert (calls[0].effort, calls[0].wanted_effort, calls[0].outcome) == (None, "high", "succeeded")
    assert "effort=not sent" in caplog.text
    assert f"Reasoning level high was not sent for extract: {model} is not known to accept one" in caplog.text


def test_a_saved_api_level_the_model_does_not_offer_is_replaced_by_a_lower_one(stub_api, monkeypatch, tmp_path):
    from app.services import model_provider

    state = tmp_path / "provider"
    model_provider.save_provider(state, "claude")
    model_provider.save_model_rules(state, "claude", {"document": {"model": "claude-sonnet-4-6", "effort": "xhigh"}})
    monkeypatch.setattr(get_settings(), "local_model_provider_file", state)
    monkeypatch.setattr(get_settings(), "local_model_live_calls", True)
    with model_provider.recording_calls() as calls:
        body = _send("translate", "claude-sonnet-5")
    assert (body["model"], body["output_config"]) == ("claude-sonnet-4-6", {"effort": "high"})
    assert (calls[0].source, calls[0].effort, calls[0].wanted_effort) == ("group", "high", "xhigh")
