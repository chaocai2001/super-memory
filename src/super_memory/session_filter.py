"""Exclude Super-RSI learning sessions without importing its runtime."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .rsi_invocations import tool_runs_auto

RSI_PREFIXES = ("super-rsi review", "super-rsi learning")
MEMORY_PREFIXES = ("super-memory digest", "你是 super-memory 记忆系统的无人值守消化 worker")
CONTEXT_WRAPPER = re.compile(
    r"^(?:# AGENTS\.md instructions(?: for [^\n]+)?\r?\n\s*<INSTRUCTIONS>.*?</INSTRUCTIONS>"
    r"|<(?P<tag>environment_context|app-context|user_instructions)(?:\s[^>]*|)>.*?</(?P=tag)>)", re.DOTALL,
)
CONTEXT_START = re.compile(
    r"^(?:# AGENTS\.md instructions(?: for [^\n]+)?\r?\n\s*<INSTRUCTIONS>"
    r"|<(?:environment_context|app-context|user_instructions)(?:\s|>))",
)
RENDERED_ROLE = re.compile(r"(?m)^(?:\[[^\]\n]+\]\s*)?(USER|ASSISTANT|TOOL CALL|TOOL OUT):\s*")


def task_text(text: str) -> str:
    text = text.strip()
    while match := CONTEXT_WRAPPER.match(text):
        text = text[match.end():].strip()
    return "" if CONTEXT_START.match(text) else text


def is_rsi_prompt(text: str) -> bool:
    text = task_text(text)
    return any(text == prefix or (text.startswith(prefix) and text[len(prefix):len(prefix) + 1].isspace())
               for prefix in RSI_PREFIXES)


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(item.get("text", "") for item in content or []
                     if isinstance(item, dict) and item.get("type") in {"text", "input_text", "output_text"})


def _record_parts(record: dict):
    kind = record.get("type")
    if kind in {"user", "assistant", "queue-operation"}:
        if record.get("isSidechain") or record.get("isMeta") or (record.get("origin") or {}).get("kind") not in {None, "human"}:
            return "", []
        if kind == "queue-operation":
            return task_text(_content_text(record.get("content"))), []
    if kind == "response_item":
        message = record.get("payload") or {}
        if not isinstance(message, dict):
            return "", []
        if message.get("type") in {"function_call", "custom_tool_call"}:
            return "", [(message.get("name", ""), message.get("input") or message.get("arguments") or "")]
    elif kind == "context.append_loop_event":
        event = record.get("event") or {}
        if event.get("type") == "tool.call":
            return "", [(event.get("name", ""), event.get("arguments", event.get("argsRaw", event.get("args", ""))))]
        return "", []
    elif kind == "agent.message.appended":
        envelope = record.get("message") or {}
        message = envelope.get("message") or {}
        origin = (envelope.get("meta") or {}).get("origin") or {}
        if message.get("role") == "user" and origin.get("kind", "user") != "user":
            return "", []
    elif kind in {"context.append_message", "user", "assistant"}:
        message = record.get("message") or {}
    else:
        return "", []
    if not isinstance(message, dict):
        return "", []
    role = message.get("role")
    if role == "user" and (message.get("origin") or {}).get("kind", "user") in {"user", "human"}:
        return task_text(_content_text(message.get("content"))), []
    calls = []
    if role == "assistant":
        for call in message.get("toolCalls") or []:
            if isinstance(call, dict):
                calls.append((call.get("name", ""), call.get("arguments", call.get("argsRaw", call.get("args", "")))))
        for item in message.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "tool_use":
                calls.append((item.get("name", ""), item.get("input") or {}))
    return "", calls


def is_rsi_session(path: Path) -> bool:
    first_user = False
    try:
        with path.open("rb") as handle:
            for line in handle:
                if not line.endswith(b"\n"):
                    break
                try:
                    record = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if not isinstance(record, dict):
                    continue
                prompt, calls = _record_parts(record)
                if prompt and not first_user:
                    first_user = True
                    if is_rsi_prompt(prompt) or prompt.startswith(MEMORY_PREFIXES):
                        return True
                if any(tool_runs_auto(name, arguments) for name, arguments in calls):
                    return True
    except OSError:
        pass
    return False


def is_rsi_turns(turns, check_prompt: bool = True) -> bool:
    first_user = False
    for role, text in turns:
        if role == "user" and (prompt := task_text(text)) and not first_user:
            first_user = True
            if check_prompt and (is_rsi_prompt(prompt) or prompt.startswith(MEMORY_PREFIXES)):
                return True
        if role == "tool":
            name, separator, arguments = text.partition(": ")
            if separator and tool_runs_auto(name, arguments):
                return True
    return False


def is_rsi_transcript(transcript) -> bool:
    return transcript is not None and is_rsi_turns((turn.role, turn.text) for turn in transcript.turns)


def is_rsi_checkpoint(meta: dict) -> bool:
    path = Path(meta.get("source_file") or "")
    if path.is_file() and path.suffix == ".jsonl":
        return is_rsi_session(path)
    text = meta.get("transcript") or ""
    matches = list(RENDERED_ROLE.finditer(text))
    roles = {"USER": "user", "ASSISTANT": "assistant", "TOOL CALL": "tool", "TOOL OUT": "tool_output"}
    return is_rsi_turns(((roles[match.group(1)], text[match.end():matches[index + 1].start() if index + 1 < len(matches) else len(text)])
                         for index, match in enumerate(matches)), check_prompt=meta.get("start_offset") == 0)
