"""OpenAI-compatible chat-completions client for the SVAF runner (System B).

Provider settings are read from ``SVAF_MODEL_*`` environment variables only
when :func:`provider_config` is called. No request is made without an explicit
:meth:`ModelClient.chat` call and a complete provider configuration.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

import httpx

_TRUTHY = {"1", "true", "yes"}


class ModelError(RuntimeError):
    """Provider configuration or model call failure."""


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _optional_float(name: str) -> float | None:
    raw = _env(name)
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def provider_config() -> dict | None:
    """Return provider settings from env, or ``None`` if required ones are missing.

    Required: ``SVAF_MODEL_BASE_URL``, ``SVAF_MODEL_API_KEY``, ``SVAF_MODEL``.
    Optional: ``SVAF_MODEL_SCOUT``/``SVAF_MODEL_ANSWER`` (default to
    ``SVAF_MODEL``), ``SVAF_MODEL_SCOUT_AUDIO`` (truthy ``1``/``true``/``yes``),
    ``SVAF_MODEL_PRICE_IN``/``SVAF_MODEL_PRICE_OUT`` (USD per 1M tokens;
    unparseable values are treated as unset).
    """
    base_url = _env("SVAF_MODEL_BASE_URL").rstrip("/")
    api_key = _env("SVAF_MODEL_API_KEY")
    model = _env("SVAF_MODEL")
    if not base_url or not api_key or not model:
        return None
    return {
        "base_url": base_url,
        "api_key": api_key,
        "model": model,
        "scout_model": _env("SVAF_MODEL_SCOUT") or model,
        "answer_model": _env("SVAF_MODEL_ANSWER") or model,
        "supports_audio": _env("SVAF_MODEL_SCOUT_AUDIO").lower() in _TRUTHY,
        "price_in": _optional_float("SVAF_MODEL_PRICE_IN"),
        "price_out": _optional_float("SVAF_MODEL_PRICE_OUT"),
    }


def configured() -> bool:
    """Whether a complete provider configuration is present in env."""
    return provider_config() is not None


def image_part(data: bytes, mime: str = "image/jpeg") -> dict:
    """Build an OpenAI-style image content part from raw bytes."""
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}


def audio_part(data: bytes, fmt: str = "wav") -> dict:
    """Build an OpenAI-style ``input_audio`` content part from raw bytes."""
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "input_audio", "input_audio": {"data": encoded, "format": fmt}}


def parse_json_content(content: str) -> dict:
    """Extract the first JSON object from model text (fences/prose tolerated)."""
    if not isinstance(content, str) or not content.strip():
        raise ModelError("model output is empty")
    text = content.strip()
    start = text.find("{")
    if start < 0:
        raise ModelError("model output is not JSON: no object found")
    try:
        obj, _ = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError as exc:
        raise ModelError(f"model output is not valid JSON: {exc}") from exc
    return obj


def _token_count(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _content_text(content: object) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part["text"]
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    raise ModelError("model call failed: unsupported message content")


def _usage(data: dict) -> dict:
    raw = data.get("usage")
    if not isinstance(raw, dict):
        return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    prompt = _token_count(raw.get("prompt_tokens"))
    completion = _token_count(raw.get("completion_tokens"))
    raw_total = raw.get("total_tokens")
    total = prompt + completion if raw_total is None else _token_count(raw_total)
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
    }


class ModelClient:
    """Chat client bound to one provider config.

    An injected ``httpx.Client`` is borrowed (``close()`` leaves it open); an
    internally created client is owned and closed by :meth:`close`.
    """

    def __init__(
        self,
        config: dict,
        *,
        client: httpx.Client | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.config = config
        self._owns_client = client is None
        self.client = client if client is not None else httpx.Client(timeout=timeout)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def chat(
        self,
        messages: list[dict],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
    ) -> dict:
        """POST one chat completion and return content, model and token usage.

        Missing usage yields zeros (a missing ``total_tokens`` is the sum of
        prompt and completion tokens); content parts are joined via ``text``.
        """
        missing = [
            key
            for key in ("base_url", "api_key", "model")
            if not str(self.config.get(key) or "").strip()
        ]
        if missing:
            raise ModelError(
                f"model call failed: missing provider config: {', '.join(missing)}"
            )
        used_model = model or self.config["model"]
        url = f"{str(self.config['base_url']).rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {"model": used_model, "messages": messages}
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        headers = {"Authorization": f"Bearer {self.config['api_key']}"}
        try:
            response = self.client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise ModelError(
                f"model call failed: {type(exc).__name__}: {exc}"
            ) from exc
        if response.status_code != 200:
            raise ModelError(
                f"model call failed: HTTP {response.status_code}: {response.text[:300]}"
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise ModelError(f"model call failed: invalid JSON response: {exc}") from exc
        if not isinstance(data, dict):
            raise ModelError("model call failed: response JSON is not an object")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ModelError("model call failed: response has no choices")
        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise ModelError("model call failed: response choice has no message")
        return {
            "content": _content_text(message.get("content")),
            "model": str(data.get("model") or used_model),
            "usage": _usage(data),
        }

    def estimate_cost(self, usage: dict) -> float | None:
        """USD cost from token usage, or ``None`` unless both prices are set."""
        price_in = self.config.get("price_in")
        price_out = self.config.get("price_out")
        if price_in is None or price_out is None:
            return None
        prompt = _token_count(usage.get("prompt_tokens")) if isinstance(usage, dict) else 0
        completion = (
            _token_count(usage.get("completion_tokens")) if isinstance(usage, dict) else 0
        )
        return (prompt * float(price_in) + completion * float(price_out)) / 1_000_000
