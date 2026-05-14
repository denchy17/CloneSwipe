"""Thin Anthropic /v1/messages client with logging, timeouts and cost reporting.

Mirrors the previous TypeScript ``lib/claude.ts`` so the backend behaves
identically (same model defaults, same pricing, same log shape).
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, asdict
from typing import Any, Optional

import requests

log = logging.getLogger("claude")

DEFAULT_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")

# USD per 1M tokens (Anthropic public pricing). Update as it changes.
PRICING: dict[str, dict[str, float]] = {
    "claude-sonnet-4-5":          {"input": 3.0,  "output": 15.0},
    "claude-sonnet-4-6":          {"input": 3.0,  "output": 15.0},
    "claude-sonnet-4-7":          {"input": 3.0,  "output": 15.0},
    "claude-opus-4-5":            {"input": 15.0, "output": 75.0},
    "claude-opus-4-7":            {"input": 15.0, "output": 75.0},
    "claude-3-haiku-20240307":    {"input": 0.25, "output": 1.25},
}


def _price_for(model: str) -> dict[str, float]:
    if model in PRICING:
        return PRICING[model]
    for k in PRICING:
        if model.startswith(k.split("-20")[0]):
            return PRICING[k]
    return {"input": 0.0, "output": 0.0}


@dataclass
class ClaudeUsage:
    model: str
    promptTokens: int
    completionTokens: int
    totalTokens: int
    cost: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ClaudeResult:
    text: str
    usage: ClaudeUsage


class ClaudeError(Exception):
    """Raised on any Claude API failure (timeout, network, HTTP error)."""


def call_claude(
    prompt: str,
    *,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    temperature: float = 0.8,
    max_tokens: int = 8192,
    system_instruction: Optional[str] = None,
    timeout_s: float = 300.0,
    label: str = "",
) -> ClaudeResult:
    """Call Claude /v1/messages and return parsed text + usage/cost."""
    key = api_key or os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise ClaudeError("No Anthropic API key set (ANTHROPIC_API_KEY)")

    used_model = model or DEFAULT_MODEL
    log_prefix = f"[claude:{label}]" if label else "[claude]"

    body: dict[str, Any] = {
        "model": used_model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system_instruction:
        body["system"] = system_instruction

    log.info(
        "%s → POST /v1/messages model=%s maxTokens=%d promptChars=%d sysChars=%d",
        log_prefix,
        used_model,
        max_tokens,
        len(prompt),
        len(system_instruction or ""),
    )

    t0 = time.time()
    try:
        res = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=body,
            timeout=timeout_s,
        )
    except requests.exceptions.Timeout:
        dt = int((time.time() - t0) * 1000)
        msg = (
            f"Anthropic API timed out after {dt} ms (limit {int(timeout_s * 1000)} ms). "
            "Try a smaller max_tokens or shorter input."
        )
        log.error("%s ✗ %s", log_prefix, msg)
        raise ClaudeError(msg)
    except requests.exceptions.RequestException as e:
        dt = int((time.time() - t0) * 1000)
        msg = f"Network error contacting Anthropic after {dt} ms: {e}"
        log.error("%s ✗ %s", log_prefix, msg)
        raise ClaudeError(msg)

    if res.status_code != 200:
        dt = int((time.time() - t0) * 1000)
        body_text = res.text[:400]
        log.error(
            "%s ✗ HTTP %d after %dms — %s",
            log_prefix, res.status_code, dt, body_text,
        )
        raise ClaudeError(f"Claude HTTP {res.status_code}: {body_text}")

    data = res.json()
    parts = data.get("content") or []
    text = "".join(p.get("text", "") for p in parts if p.get("type") == "text").strip()
    if not text:
        log.error("%s ✗ no text in response", log_prefix)
        raise ClaudeError("Claude returned no text")

    if data.get("stop_reason") == "max_tokens":
        log.warning(
            "%s ⚠ stop_reason=max_tokens (%d). Output may be truncated.",
            log_prefix, max_tokens,
        )

    usage_in = int((data.get("usage") or {}).get("input_tokens") or 0)
    usage_out = int((data.get("usage") or {}).get("output_tokens") or 0)
    usage_total = usage_in + usage_out
    pricing = _price_for(used_model)
    input_usd = usage_in / 1_000_000 * pricing["input"]
    output_usd = usage_out / 1_000_000 * pricing["output"]

    dt = int((time.time() - t0) * 1000)
    log.info(
        "%s ✓ %dms stop=%s tokens=in:%d/out:%d/total:%d cost=$%.4f outChars=%d",
        log_prefix, dt, data.get("stop_reason"),
        usage_in, usage_out, usage_total, input_usd + output_usd, len(text),
    )

    return ClaudeResult(
        text=text,
        usage=ClaudeUsage(
            model=used_model,
            promptTokens=usage_in,
            completionTokens=usage_out,
            totalTokens=usage_total,
            cost={
                "inputUsd": round(input_usd, 6),
                "outputUsd": round(output_usd, 6),
                "totalUsd": round(input_usd + output_usd, 6),
                "pricing": {
                    "inputPerMTokens": pricing["input"],
                    "outputPerMTokens": pricing["output"],
                },
            },
        ),
    )
