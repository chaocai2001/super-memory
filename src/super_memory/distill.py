"""Call an OpenAI-compatible chat API to distill transcripts into wiki ops."""

from __future__ import annotations

import json
import os
import re
import tomllib
import urllib.request
import urllib.error
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .prompts import DISTILL_SYSTEM, build_distill_user_prompt


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str


class DistillError(RuntimeError):
    pass


def _strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments (string-aware) and trailing commas."""
    out = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def _opencode_llm_defaults() -> dict:
    """Read base_url/api_key/model from opencode config (~/.config/opencode/opencode.json[c])."""
    cfg: dict = {}
    for name in ("opencode.jsonc", "opencode.json"):
        path = Path.home() / ".config" / "opencode" / name
        if not path.is_file():
            continue
        try:
            cfg = json.loads(_strip_jsonc(path.read_text()))
        except (json.JSONDecodeError, OSError):
            continue
        if cfg:
            break
    providers = cfg.get("provider") or {}
    if not isinstance(providers, dict) or not providers:
        return {}
    disabled = set(cfg.get("disabled_providers") or [])

    provider_name = model = ""
    top_model = str(cfg.get("model") or "")
    if "/" in top_model:
        pname, mname = top_model.split("/", 1)
        if pname in providers:
            provider_name, model = pname, mname
    if not provider_name:
        provider_name = next((p for p in providers if p not in disabled), "")
    if not provider_name:
        return {}
    provider = providers.get(provider_name) or {}
    if not model:
        models = provider.get("models") or {}
        model = next(iter(models), "") if isinstance(models, dict) else ""

    options = provider.get("options") or {}
    base_url = options.get("baseURL") or options.get("baseUrl") or ""
    api_key = options.get("apiKey") or ""
    m = re.fullmatch(r"\{env:(\w+)\}", api_key)
    if m:
        api_key = os.environ.get(m.group(1), "")
    if not api_key:
        try:
            auth = json.loads((Path.home() / ".local" / "share" / "opencode" / "auth.json").read_text())
            entry = auth.get(provider_name) or {}
            api_key = entry.get("key") or ""
        except (json.JSONDecodeError, OSError):
            pass
    return {"base_url": base_url, "api_key": api_key, "model": model}


def _kimi_llm_defaults() -> dict:
    """Read OpenAI-compatible settings from Kimi Code config without using OAuth credentials."""
    kimi_home = Path(os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code")
    try:
        cfg = tomllib.loads((kimi_home / "config.toml").read_text())
    except (tomllib.TOMLDecodeError, OSError):
        return {}
    alias = cfg.get("default_model", "")
    model_config = (cfg.get("models") or {}).get(alias, {})
    provider = (cfg.get("providers") or {}).get(model_config.get("provider", ""), {})
    env = provider.get("env") or {}
    api_key = provider.get("api_key", "")
    if not api_key and provider.get("api_key_env"):
        api_key = os.environ.get(provider["api_key_env"], "")
    if not api_key:
        api_key = env.get("KIMI_API_KEY") or env.get("OPENAI_API_KEY") or ""
    return {
        "base_url": provider.get("base_url", ""),
        "api_key": api_key,
        "model": model_config.get("model", ""),
    }


def _codex_llm_defaults() -> dict:
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        cfg = tomllib.loads((home / "config.toml").read_text())
    except (tomllib.TOMLDecodeError, OSError):
        return {}
    provider = (cfg.get("model_providers") or {}).get(cfg.get("model_provider", ""), {})
    env_key = provider.get("env_key")
    return {
        "base_url": provider.get("base_url", ""),
        "api_key": os.environ.get(env_key, "") if env_key else "",
        "model": cfg.get("model", ""),
    }


def _http_origin(url: str) -> tuple[str, str, int] | None:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return parsed.scheme, parsed.hostname, port


def load_config() -> LLMConfig:
    """Apply explicit overrides to the first usable provider configuration."""
    base_url = os.environ.get("SUPER_MEMORY_BASE_URL", "").rstrip("/")
    api_key = os.environ.get("SUPER_MEMORY_API_KEY", "")
    model = os.environ.get("SUPER_MEMORY_MODEL", "")
    if base_url and api_key and model:
        return LLMConfig(base_url, api_key, model)

    for load_defaults in (_codex_llm_defaults, _opencode_llm_defaults, _kimi_llm_defaults):
        provider = load_defaults()
        provider_url = provider.get("base_url", "")
        if base_url and not api_key:
            # A stored credential is only valid for its configured origin.
            origin = _http_origin(base_url)
            if origin is None or origin != _http_origin(provider_url):
                continue
        candidate = LLMConfig(
            (base_url or provider_url).rstrip("/"),
            api_key or provider.get("api_key", ""),
            model or provider.get("model", ""),
        )
        if candidate.base_url and candidate.api_key and candidate.model:
            return candidate

    raise DistillError(
        "Missing LLM settings for a single provider. Set SUPER_MEMORY_BASE_URL, "
        "SUPER_MEMORY_API_KEY and SUPER_MEMORY_MODEL, or configure a provider with an API key."
    )


def _chat_completion(cfg: LLMConfig, messages: list[dict], use_json_mode: bool) -> str:
    body: dict = {
        "model": cfg.model,
        "messages": messages,
        "temperature": 0.2,
    }
    if use_json_mode:
        body["response_format"] = {"type": "json_object"}

    req = urllib.request.Request(
        cfg.base_url + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg.api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:500].decode("utf-8", errors="replace")
        raise DistillError(f"LLM API HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise DistillError(f"LLM API request failed: {e}") from e

    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise DistillError(f"Unexpected LLM response shape: {str(data)[:300]}") from e


def _extract_json(text: str) -> dict:
    if not isinstance(text, str):
        raise DistillError(f"Expected text in LLM response, got {type(text).__name__}")
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
        if m:
            return json.loads(m.group(1))
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise DistillError(f"Could not parse JSON from LLM output: {text[:300]}") from e
    raise DistillError(f"Could not parse JSON from LLM output: {text[:300]}")


def validate_ops(data: dict) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("ops"), list):
        raise DistillError("LLM output missing 'ops' list")
    ops = data["ops"]
    for index, op in enumerate(ops):
        label = f"ops[{index}]"
        if not isinstance(op, dict):
            raise DistillError(f"{label} must be an object")
        if op.get("action") not in ("create", "append", "revise"):
            raise DistillError(f"{label}.action must be create, append or revise")
        required = ("page", "content", "summary") if op["action"] == "create" else ("page", "content")
        for field in required:
            if not isinstance(op.get(field), str) or not op[field].strip():
                raise DistillError(f"{label}.{field} must be a nonempty string")
        for field in ("title", "section", "summary"):
            if field in op and not isinstance(op[field], str):
                raise DistillError(f"{label}.{field} must be a string")
        links = op.get("links", [])
        if not isinstance(links, list) or any(not isinstance(link, str) or not link.strip() for link in links):
            raise DistillError(f"{label}.links must be a list of nonempty strings")
    log_entry = data.get("log_entry", "")
    if not isinstance(log_entry, str):
        raise DistillError("log_entry must be a string")
    return {"ops": ops, "log_entry": log_entry.strip()}


def distill(transcript_text: str, index_summary: str, session_id: str, date: str,
            cfg: LLMConfig | None = None) -> dict:
    cfg = cfg or load_config()
    messages = [
        {"role": "system", "content": DISTILL_SYSTEM},
        {"role": "user", "content": build_distill_user_prompt(transcript_text, index_summary, session_id, date)},
    ]
    try:
        raw = _chat_completion(cfg, messages, use_json_mode=True)
    except DistillError:
        raw = _chat_completion(cfg, messages, use_json_mode=False)
    return validate_ops(_extract_json(raw))
