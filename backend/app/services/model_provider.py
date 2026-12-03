"""Opt-in, machine-local model selection. Only the provider ID is stored."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal


def claude_status(api_key: str, model: str) -> Literal["needs_key", "verified", "unavailable"]:
    if not api_key:
        return "needs_key"
    from anthropic import Anthropic, APIError

    try:
        with Anthropic(api_key=api_key, timeout=4, max_retries=0) as client:
            client.models.retrieve(model)
    except APIError:
        return "unavailable"
    return "verified"


Provider = Literal["codex", "claude"]


def saved_provider(path: Path) -> Provider | None:
    try:
        selected = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    if selected == "codex":
        return "codex"
    if selected == "claude":
        return "claude"
    return None


def save_provider(path: Path, provider: Provider) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        tmp = Path(pending.name)
        pending.write(provider.encode("ascii"))
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def codex_status() -> Literal["missing", "sign_in_needed", "ready", "unavailable"]:
    executable = shutil.which("codex")
    if not executable:
        return "missing"
    try:
        result = subprocess.run(
            [executable, "login", "status"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"
    return "ready" if result.returncode == 0 else "sign_in_needed"



Task = Literal["document", "search"]


def _rules_path(path: Path, provider: Provider) -> Path:
    return path.with_name(f"{path.name}.{provider}-models.json")


def read_model_rules(path: Path, provider: Provider) -> dict[str, dict[str, str]]:
    rules_path = _rules_path(path, provider)
    try:
        payload = json.loads(rules_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(payload, dict):
        raise ValueError("Invalid saved model settings.")
    for task, rule in payload.items():
        if task not in ("document", "search") or not isinstance(rule, dict):
            raise ValueError("Invalid saved model rule.")
        if set(rule) - {"model", "effort"} or not isinstance(rule.get("model"), str):
            raise ValueError("Invalid saved model rule.")
        if "effort" in rule and not isinstance(rule["effort"], str):
            raise ValueError("Invalid saved reasoning effort.")
    return payload


def save_model_rules(path: Path, provider: Provider, rules: dict[str, dict[str, str]]) -> None:
    path = _rules_path(path, provider)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        tmp = Path(pending.name)
        pending.write(json.dumps(rules).encode("utf-8"))
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def model_rule(path: Path | None, provider: Provider, verb: str) -> dict[str, str]:
    if path is None:
        return {}
    return read_model_rules(path, provider).get("search" if verb == "search" else "document", {})
