"""Local-only setup endpoints; never return credentials or CLI output."""
from ipaddress import ip_address
from shutil import which
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.config import get_settings
from app.services import model_provider

router = APIRouter(prefix="/admin/model-provider", tags=["model provider"])


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host or "").is_loopback
    except ValueError:
        return False


def _local(request: Request) -> bool:
    if not request.client or not _loopback(request.client.host) or not _loopback(request.url.hostname):
        return False
    origin = request.headers.get("origin")
    try:
        return origin is None or _loopback(urlsplit(origin).hostname)
    except ValueError:
        return False


class Choice(BaseModel):
    provider: model_provider.Provider


@router.get("")
def status(request: Request):
    settings = get_settings()
    path = settings.local_model_provider_file
    if path is None or not _local(request):
        return {"enabled": False, "selected": None, "codex": "missing", "claude": "needs_key", "claude_cli": False}
    return {
        "enabled": True,
        "selected": model_provider.saved_provider(path),
        "codex": model_provider.codex_status(),
        "claude_cli": which("claude") is not None,
        "claude": model_provider.claude_status(settings.anthropic_api_key, settings.anthropic_model),
    }


@router.put("")
def choose(choice: Choice, request: Request):
    settings = get_settings()
    path = settings.local_model_provider_file
    if path is None or not _local(request):
        raise HTTPException(404)
    if choice.provider == "codex" and model_provider.codex_status() != "ready":
        raise HTTPException(409, "Codex CLI is not signed in or unavailable.")
    if choice.provider == "claude" and model_provider.claude_status(settings.anthropic_api_key, settings.anthropic_model) != "verified":
        raise HTTPException(409, "Claude API connection could not be verified.")
    model_provider.save_provider(path, choice.provider)
    return status(request)
