"""Discover provider metadata without starting inference or sending documents."""
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from queue import Empty, Queue
from threading import Thread
from typing import Any

from anthropic import APIError, Anthropic

EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")


def eligible_model(model_id: str) -> bool:
    """Keep premium reasoning families out of the picker and its execution path."""
    families = set(re.split(r"[^a-z0-9]+", model_id.casefold()))
    return not families.intersection({"astra", "fable", "mythos", "opus"})


@dataclass(frozen=True)
class ModelOption:
    id: str
    name: str
    image: bool
    efforts: tuple[str, ...]


def codex_option(row: dict[str, Any]) -> ModelOption:
    supported = {entry.get("reasoningEffort") for entry in row.get("supportedReasoningEfforts", [])}
    return ModelOption(
        row["model"], row["displayName"], "image" in row.get("inputModalities", []),
        tuple(level for level in EFFORTS if level in supported),
    )


def claude_option(row: dict[str, Any]) -> ModelOption:
    capabilities = row.get("capabilities") or {}
    effort = capabilities.get("effort") or {}
    return ModelOption(
        row["id"], row["display_name"], bool((capabilities.get("image_input") or {}).get("supported")),
        tuple(level for level in EFFORTS if (effort.get(level) or {}).get("supported")),
    )


def codex_models() -> list[ModelOption] | None:
    executable = shutil.which("codex")
    if not executable:
        return None
    messages = [
        {"id": 0, "method": "initialize",
         "params": {"clientInfo": {"name": "serviceledger_model_picker", "version": "1.0.0"}}},
        {"method": "initialized"},
        {"id": 1, "method": "model/list", "params": {"limit": 100, "includeHidden": False, "modelProvider": "openai"}},
    ]
    try:
        with subprocess.Popen(
            [executable, "app-server", "--listen", "stdio://"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8",
        ) as proc:
            try:
                stdin, stdout = proc.stdin, proc.stdout
                assert stdin is not None and stdout is not None
                answers: Queue[dict[str, Any] | None] = Queue(maxsize=1)

                def read() -> None:
                    try:
                        for line in stdout:
                            msg = json.loads(line)
                            if msg.get("id") == 1:
                                answers.put(msg)
                                return
                    except (OSError, ValueError):
                        pass
                    answers.put(None)

                reader = Thread(target=read, daemon=True)
                reader.start()
                stdin.write("".join(json.dumps(message) + "\n" for message in messages))
                stdin.flush()
                answer = answers.get(timeout=8)
            finally:
                if proc.poll() is None:
                    proc.kill()
        result = (answer or {}).get("result")
        if not result or result.get("nextCursor"):
            return None
        return [codex_option(row) for row in result["data"] if not row.get("hidden")]
    except (Empty, OSError, KeyError, TypeError, ValueError):
        return None


def claude_models(api_key: str) -> list[ModelOption] | None:
    if not api_key:
        return None
    try:
        with Anthropic(api_key=api_key, timeout=4, max_retries=0) as client:
            return [
                claude_option(row.model_dump()) for row in client.models.list(limit=100)
                if row.lifecycle == "active"
            ]
    except (APIError, OSError, KeyError, TypeError, ValueError):
        return None
