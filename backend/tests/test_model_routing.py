"""Per-task model and reasoning choice: which provider, model and level each kind of
model call uses, the recommended defaults, and the Admin endpoints that save them."""
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.routers import model_provider as router
from app.services import (
    claude_cli_local,
    claude_client,
    codex_local,
    model_catalog,
    model_provider,
)
from app.services.model_catalog import ModelOption
from app.services.model_provider import (
    recommended,
    route,
    save_model_rules,
    save_provider,
)


@pytest.fixture(autouse=True)
def _no_codex_list(monkeypatch):
    """No test here starts the real Codex CLI: its model list is unavailable unless a test
    sets one, so the recommendation falls back to the configured model."""
    monkeypatch.setattr(model_catalog, "codex_models_cached", lambda: None)


def picker(tmp_path, provider, **rules):
    state = tmp_path / "provider"
    save_provider(state, provider)
    save_model_rules(state, provider, rules)
    return Settings(local_model_provider_file=state, view_prompts=False, local_model_live_calls=True)


def test_a_task_rule_wins_then_its_group_then_the_recommendation(tmp_path):
    settings = picker(tmp_path, "claude_cli",
                      document={"model": "claude-sonnet-5-5", "effort": "high"},
                      classify={"model": "claude-haiku-5-5", "effort": "low"})
    assert route("classify", settings) == model_provider.Route(
        "claude_cli", "classify", "claude-haiku-5-5", "low", "task")
    for task in ("extract", "translate", "language_check"):
        assert route(task, settings) == model_provider.Route(
            "claude_cli", task, "claude-sonnet-5-5", "high", "group")
    assert route("search", settings) == model_provider.Route(
        "claude_cli", "search", "haiku", "medium", "recommended")


def test_recommended_defaults_follow_each_providers_current_models():
    settings = Settings()
    assert recommended(settings, "codex", "extract") == model_provider.Choice("gpt-6.1-terra", "low")
    assert recommended(settings, "codex", "search") == model_provider.Choice("gpt-6-luna", "low")
    assert recommended(settings, "claude", "translate") == model_provider.Choice(settings.anthropic_model, "high")
    assert recommended(settings, "claude", "search") == model_provider.Choice(settings.anthropic_search_model, "medium")
    assert recommended(settings, "claude_cli", "classify") == model_provider.Choice("sonnet", "medium")
    assert recommended(settings, "claude_cli", "search") == model_provider.Choice("haiku", "medium")


def option(model_id, image=True, efforts=("low", "medium")):
    return ModelOption(model_id, model_id, image, efforts)


def test_the_recommendation_is_the_newest_model_of_the_configured_tier(monkeypatch):
    listed = [option("gpt-6.1-terra"), option("gpt-6.3-terra"), option("gpt-6.2-sol"),
              option("gpt-6-luna"), option("gpt-6.5-luna", image=False), option("gpt-5.6-luna"),
              option("gpt-7-terra", efforts=("medium",)), option("gpt-7-astra-terra")]
    monkeypatch.setattr(model_catalog, "codex_models_cached", lambda: listed)
    settings = Settings()
    # gpt-7-terra is the newest Terra; it has no "low" level, so its nearest one is sent.
    # The premium gpt-7-astra-terra is never recommended.
    assert recommended(settings, "codex", "extract") == model_provider.Choice("gpt-7-terra", "medium")
    # Search may use a text-only model; document tasks may not.
    assert recommended(settings, "codex", "search") == model_provider.Choice("gpt-6.5-luna", "low")
    listed.remove(option("gpt-7-terra", efforts=("medium",)))
    assert recommended(settings, "codex", "classify") == model_provider.Choice("gpt-6.3-terra", "low")


def test_tier_and_version_are_read_from_the_model_id():
    assert model_provider.tier_of("gpt-6.1-terra") == "terra"
    assert model_provider.tier_of("claude-sonnet-5-5") == "sonnet"
    assert model_provider.tier_of("claude-haiku-4-5-20251001") == "haiku"
    assert model_provider.version_of("gpt-6.1-terra") > model_provider.version_of("gpt-6-terra")
    assert model_provider.version_of("gpt-6-luna") > model_provider.version_of("gpt-5.6-luna")
    assert model_catalog.newest_in_tier([option("gpt-6-sol")], "terra", image=True) is None


def test_a_cli_tier_alias_accepts_only_a_model_of_that_tier():
    assert model_provider.satisfies("sonnet", "claude-sonnet-5-5")
    assert model_provider.satisfies("sonnet", "claude-sonnet-6")
    assert not model_provider.satisfies("sonnet", "claude-haiku-5-5")
    assert not model_provider.satisfies("sonnet", "gpt-6-sonnet")
    assert not model_provider.satisfies("claude-sonnet-5-5", "claude-sonnet-6")


@pytest.mark.parametrize("provider", ["codex", "claude_cli"])
@pytest.mark.parametrize("task", model_provider.TASKS)
@pytest.mark.parametrize("saved", [False, True])
def test_every_cli_call_names_a_reasoning_level(tmp_path, provider, task, saved):
    """Also with a rule saved before levels were required."""
    rules = {model_provider.GROUP_OF[task]: {"model": "some-model"}} if saved else {}
    settings = picker(tmp_path, provider, **rules)
    assert route(task, settings).effort == {"codex": "low", "claude_cli": "medium"}[provider]


def test_a_level_the_model_does_not_offer_is_replaced_by_a_lower_one_and_kept_as_wanted(monkeypatch):
    monkeypatch.setattr(model_catalog, "codex_models_cached", lambda: [
        option("gap", efforts=("minimal", "medium", "high")), option("no-levels", efforts=())])
    Level = model_provider.Level

    def level(model, saved=None, **settings):
        return model_provider.resolve_level(Settings(**settings), "codex", "extract", model, saved)

    assert level("gap") == Level("minimal", "low")
    assert level("gap", "xhigh") == Level("high", "xhigh")
    assert level("gap", "none") == Level("minimal", "none")  # nothing lower is offered
    assert level("gap", codex_default_effort="high") == Level("high")
    assert level("no-levels") == Level(None, "low")
    assert level("not-in-the-list", "high") == Level("high")


@pytest.mark.parametrize(("model", "efforts"), [
    ("claude-sonnet-5", ("low", "medium", "high", "xhigh", "max")),
    ("claude-haiku-5-5", ("low", "medium", "high", "xhigh", "max")),
    ("claude-sonnet-6", ("low", "medium", "high", "xhigh", "max")),
    ("claude-sonnet-4-6", ("low", "medium", "high", "max")),
    ("claude-opus-4-5-20251101", ("low", "medium", "high")),
    ("claude-haiku-4-5-20251001", ()), ("claude-sonnet-4-5", ()), ("claude-3-5-haiku-20241022", ()),
    ("claude-sonnet-4-20250514", ()), ("our-deployment", None), ("sonnet", None),
])
def test_the_levels_a_claude_api_model_accepts_are_read_from_its_id(model, efforts):
    assert model_catalog.claude_api_efforts(model) == efforts


def test_a_rule_without_a_level_is_refused_and_an_old_one_shows_what_is_sent(admin, tmp_path):
    url = "/admin/model-provider/claude_cli/models"
    assert admin.put(url, json={"search": {"model": "claude-haiku-5-5"}}).status_code == 409
    save_model_rules(tmp_path / "provider", "claude_cli", {"document": {"model": "claude-haiku-5-5"}})
    assert admin.get(url).json()["rules"]["document"] == {"model": "claude-haiku-5-5", "effort": "medium"}


def test_no_saved_provider_never_falls_back(tmp_path):
    with pytest.raises(model_provider.NoProviderSelected):
        route("extract", Settings(local_model_provider_file=tmp_path / "provider"))


def test_saved_rules_must_name_a_known_task(tmp_path):
    settings = picker(tmp_path, "codex")
    save_model_rules(settings.local_model_provider_file, "codex", {"summarize": {"model": "x"}})
    with pytest.raises(ValueError):
        route("extract", settings)


def call(task, verb=None, request_kwargs=None):
    return claude_client.call_claude_tool(
        client=claude_client.get_client(), request_kwargs=request_kwargs or {"model": "call-site-model"},
        error_cls=claude_client.LiveClaudeError, logger=logging.getLogger(__name__), attachment_path="",
        verb=verb or task, gerund=task, noun=task, task=task,
    )


def test_each_task_reaches_the_claude_cli_with_its_own_model_and_level(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_client, "settings", picker(
        tmp_path, "claude_cli",
        document={"model": "claude-sonnet-5-5", "effort": "medium"},
        extract={"model": "claude-sonnet-5-5", "effort": "max"},
    ))
    cli = Mock(return_value="cli-response")
    monkeypatch.setattr(claude_cli_local, "call_claude_cli", cli)
    codex = Mock()
    monkeypatch.setattr(codex_local, "call_codex", codex)
    assert call("extract") == "cli-response"
    assert (cli.call_args.kwargs["model"], cli.call_args.kwargs["effort"]) == ("claude-sonnet-5-5", "max")
    call("language_check", verb="check the language of")
    assert cli.call_args.kwargs["effort"] == "medium"
    call("search")
    assert cli.call_args.kwargs["model"] == "haiku"
    assert cli.call_args.kwargs["effort"] == "medium"
    assert cli.call_args.args[0]["model"] == "haiku"
    codex.assert_not_called()


def test_a_cli_failure_becomes_the_callers_error(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_client, "settings", picker(tmp_path, "claude_cli"))
    monkeypatch.setattr(claude_cli_local, "call_claude_cli", Mock(side_effect=RuntimeError("usage limit")))
    with pytest.raises(claude_client.LiveClaudeError, match="Claude CLI failed during extract: usage limit"):
        call("extract")


def test_codex_keeps_low_reasoning_by_default_and_honours_a_saved_level(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_client, "settings", picker(tmp_path, "codex", translate={"model": "gpt-6.1-sol"}))
    codex = Mock(return_value="ok")
    monkeypatch.setattr(codex_local, "call_codex", codex)
    call("classify")
    assert (codex.call_args.kwargs["model"], codex.call_args.kwargs["effort"]) == ("gpt-6.1-terra", "low")
    call("translate")
    assert (codex.call_args.kwargs["model"], codex.call_args.kwargs["effort"]) == ("gpt-6.1-sol", "low")


def test_claude_api_keeps_the_call_sites_model_until_a_rule_is_saved(tmp_path, monkeypatch):
    settings = picker(tmp_path, "claude")
    monkeypatch.setattr(claude_client, "settings", settings)
    messages = Mock()
    messages.create.return_value = SimpleNamespace(usage=None)
    monkeypatch.setattr(claude_client, "_client", SimpleNamespace(messages=messages))
    monkeypatch.setattr(claude_client, "record_call", Mock())
    call("extract")
    assert messages.create.call_args.kwargs["model"] == "call-site-model"
    # A model this version cannot place gets no level, and the call says so.
    assert "output_config" not in messages.create.call_args.kwargs
    save_model_rules(settings.local_model_provider_file, "claude",
                     {"classify": {"model": "claude-haiku-5-5", "effort": "low"}})
    call("classify")
    assert messages.create.call_args.kwargs["model"] == "claude-haiku-5-5"
    assert messages.create.call_args.kwargs["output_config"] == {"effort": "low"}


def test_a_premium_model_saved_for_one_task_blocks_only_that_task(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_client, "settings", picker(tmp_path, "claude_cli", extract={"model": "claude-opus-5"}))
    cli = Mock(return_value="ok")
    monkeypatch.setattr(claude_cli_local, "call_claude_cli", cli)
    with pytest.raises(claude_client.LiveClaudeError, match="not eligible"):
        call("extract")
    cli.assert_not_called()
    assert call("classify") == "ok"


def test_each_call_is_recorded_with_its_route_and_the_model_the_reply_named(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_client, "settings", picker(tmp_path, "claude_cli",
                                                          translate={"model": "claude-haiku-5-5"}))
    replies = iter([SimpleNamespace(model="claude-sonnet-5-5"), SimpleNamespace(model="claude-haiku-5-5"),
                    SimpleNamespace(model=None)])
    monkeypatch.setattr(claude_cli_local, "call_claude_cli", lambda request, **options: next(replies))
    with model_provider.recording_calls() as calls:
        call("extract")
        call("translate")
        call("classify")
    assert [(c.task, c.requested_model, c.source, c.actual_model) for c in calls] == [
        ("extract", "sonnet", "recommended", "claude-sonnet-5-5"),
        ("translate", "claude-haiku-5-5", "task", "claude-haiku-5-5"),
        ("classify", "sonnet", "recommended", None),
    ]


def test_the_claude_api_records_the_call_sites_model_and_the_replys(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_client, "settings", picker(tmp_path, "claude"))
    messages = Mock()
    messages.create.return_value = SimpleNamespace(usage=None, model="claude-sonnet-5")
    monkeypatch.setattr(claude_client, "_client", SimpleNamespace(messages=messages))
    monkeypatch.setattr(claude_client, "record_call", Mock())
    with model_provider.recording_calls() as calls:
        call("extract")
    assert (calls[0].provider, calls[0].requested_model, calls[0].actual_model) == (
        "claude", "call-site-model", "claude-sonnet-5")


@pytest.fixture
def admin(tmp_path, monkeypatch):
    settings = Settings(local_model_provider_file=tmp_path / "provider")
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    monkeypatch.setattr(router.model_provider, "claude_cli_status", lambda: "ready")
    monkeypatch.setattr(router.model_catalog, "claude_cli_status", lambda: "ready")
    app = FastAPI()
    app.include_router(router.router)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)) as client:
        yield client


def test_claude_cli_can_be_chosen_once_signed_in_and_lists_its_models(admin):
    status = admin.put("/admin/model-provider", json={"provider": "claude_cli"}).json()
    assert status["selected"] == "claude_cli"
    assert status["claude_cli"] == "ready"
    catalog = admin.get("/admin/model-provider/claude_cli/models").json()
    assert [m["id"] for m in catalog["models"]] == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    assert set(catalog["recommended"]) == {"classify", "extract", "translate", "language_check", "search"}
    assert catalog["recommended"]["extract"] == {"model": "sonnet", "effort": "medium"}
    assert catalog["recommended"]["search"] == {"model": "haiku", "effort": "medium"}


def test_per_task_rules_are_checked_against_the_catalog(admin, monkeypatch):
    monkeypatch.setattr(router.model_catalog, "claude_cli_models", lambda: [
        ModelOption("claude-sonnet-5-5", "Sonnet", True, ("low", "high")),
        ModelOption("text-only", "Text only", False, ("low",)),
    ])
    url = "/admin/model-provider/claude_cli/models"
    assert admin.put(url, json={"language_check": {"model": "text-only", "effort": "low"}}).status_code == 409
    assert admin.put(url, json={"extract": {"model": "claude-sonnet-5-5", "effort": "max"}}).status_code == 409
    choice = {"document": {"model": "claude-sonnet-5-5", "effort": "low"},
              "extract": {"model": "claude-sonnet-5-5", "effort": "high"},
              "search": {"model": "text-only", "effort": "low"}}
    assert admin.put(url, json=choice).status_code == 200
    saved = {key: rule for key, rule in admin.get(url).json()["rules"].items() if rule}
    assert saved == choice
    monkeypatch.setattr(router.model_catalog, "claude_cli_models", lambda: None)
    assert admin.put(url, json=choice).status_code == 409


def test_the_cli_is_refused_until_it_is_signed_in(admin, monkeypatch):
    monkeypatch.setattr(router.model_provider, "claude_cli_status", lambda: "sign_in_needed")
    assert admin.put("/admin/model-provider", json={"provider": "claude_cli"}).status_code == 409


@pytest.mark.parametrize("provider", ["codex", "claude_cli", "claude"])
def test_one_request_reads_the_provider_once_and_builds_a_client_only_for_the_api(tmp_path, monkeypatch, provider):
    monkeypatch.setattr(claude_client, "settings", picker(tmp_path, provider))
    reads, built = [], []
    saved = model_provider.saved_provider
    monkeypatch.setattr(model_provider, "saved_provider", lambda path: reads.append(path) or saved(path))
    monkeypatch.setattr(codex_local, "call_codex", lambda request, **options: SimpleNamespace(model=None))
    monkeypatch.setattr(claude_cli_local, "call_claude_cli", lambda request, **options: SimpleNamespace(model=None))
    monkeypatch.setattr(claude_client, "record_call", Mock())

    def make_client():
        built.append(provider)
        # Someone picks another provider while this request is being prepared.
        save_provider(tmp_path / "provider", "codex")
        return SimpleNamespace(messages=SimpleNamespace(create=lambda **kwargs: SimpleNamespace(model=None, usage=None)))

    with model_provider.recording_calls() as calls:
        claude_client.call_claude_tool(
            make_client=make_client, request_kwargs={"model": "claude-sonnet-5"}, error_cls=claude_client.LiveClaudeError,
            logger=logging.getLogger(__name__), attachment_path="", verb="extract", gerund="extracting", noun="extraction")
    assert len(reads) == 1
    assert built == (["claude"] if provider == "claude" else [])
    assert [c.provider for c in calls] == [provider]


def test_a_saved_level_the_model_no_longer_offers_is_replaced_logged_and_recorded(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(claude_client, "settings", picker(
        tmp_path, "codex", extract={"model": "gpt-6-luna", "effort": "xhigh"}))
    monkeypatch.setattr(model_catalog, "codex_models_cached", lambda: [option("gpt-6-luna")])
    codex = Mock(return_value=SimpleNamespace(model=None))
    monkeypatch.setattr(codex_local, "call_codex", codex)
    with caplog.at_level(logging.INFO), model_provider.recording_calls() as calls:
        call("extract")
    assert codex.call_args.kwargs["effort"] == "medium"
    assert (calls[0].effort, calls[0].wanted_effort) == ("medium", "xhigh")
    assert "task=extract model=gpt-6-luna effort=medium source=task" in caplog.text
    assert "Reasoning level xhigh is not offered by gpt-6-luna; medium was sent for extract" in caplog.text
