"""High-level operations used by both the Flask API and the MCP server."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Optional

from .claude import call_claude, ClaudeError, ClaudeResult
from .deploy import deploy_to_vercel, DeployError
from .html_clean import fetch_cleaned_for_claude, FetchError
from .prompt import SYSTEM, build_user_message, extract_html
from . import storage

log = logging.getLogger("core")


@dataclass
class CloneResult:
    advertorial: dict[str, Any]
    usage: dict[str, Any]
    source_meta: dict[str, Any]


class CloneError(Exception):
    """Raised by clone() — always carries a `stage` for clear error reporting."""

    def __init__(self, message: str, stage: str = "unknown"):
        super().__init__(message)
        self.stage = stage


def clone(
    *,
    url: str,
    product: dict[str, Any],
    max_tokens: int = 16000,
    timeout_s: float = 240.0,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    request_id: str = "",
) -> CloneResult:
    """Fetch the source page, send the cleaned HTML + product to Claude in one
    call, and return the cloned advertorial (full HTML inside `customHtml`)."""

    if not url or not url.lower().startswith(("http://", "https://")):
        raise CloneError(f"Invalid URL: {url!r}", stage="validate")
    if not product or not product.get("name"):
        raise CloneError("Missing product.name", stage="validate")

    label = f"clone:{request_id}" if request_id else "clone"
    t0 = time.time()
    log.info("[%s] start url=%s product=%s", label, url, product.get("name"))

    # 1. Fetch + clean the source page
    try:
        cleaned = fetch_cleaned_for_claude(url)
    except FetchError as e:
        raise CloneError(f"Could not fetch source URL: {e}", stage="fetch")

    # 2. Single Claude call → full HTML clone
    user_msg = build_user_message(cleaned, product)
    try:
        result: ClaudeResult = call_claude(
            user_msg,
            system_instruction=SYSTEM,
            temperature=0.7,
            max_tokens=max_tokens,
            timeout_s=timeout_s,
            api_key=api_key,
            model=model,
            label=label,
        )
    except ClaudeError as e:
        raise CloneError(str(e), stage="claude")

    # 3. Validate the HTML doc
    html = extract_html(result.text)
    if "<html" not in html.lower():
        raise CloneError(
            f"Model did not return a valid HTML document (got {len(html)} chars)",
            stage="validate",
        )

    advertorial: dict[str, Any] = {
        "meta": {
            "sourceUrl": url,
            "siteName": cleaned.site_name,
        },
        "headline": product.get("name", "Untitled"),
        "subheadline": product.get("tagline"),
        "hero": {"placeholder": True},
        "blocks": [],
        "cta": {
            "headline": product.get("name", "Order Now"),
            "buttonLabel": product.get("buttonLabel") or "Order Now",
            "buttonUrl": product.get("buttonUrl"),
        },
        "product": {
            "name": product.get("name"),
            "tagline": product.get("tagline"),
            "benefits": product.get("benefits") or [],
        },
        "customHtml": html,
    }

    log.info(
        "[%s] ✓ done in %dms htmlLen=%d tokens=%d cost=$%.4f",
        label, int((time.time() - t0) * 1000),
        len(html), result.usage.totalTokens, result.usage.cost["totalUsd"],
    )

    return CloneResult(
        advertorial=advertorial,
        usage=result.usage.to_dict(),
        source_meta={
            "siteName": cleaned.site_name,
            "title": cleaned.title,
            "bytes": cleaned.byte_size,
        },
    )


def save(advertorial: dict[str, Any], slug: Optional[str] = None) -> str:
    return storage.save_advertorial(advertorial, slug=slug)


def publish(
    *,
    advertorial: dict[str, Any],
    project_name: Optional[str] = None,
    vercel_token: Optional[str] = None,
    team_id: Optional[str] = None,
    custom_domain: Optional[str] = None,
) -> dict[str, Any]:
    """Deploy the given advertorial to Vercel."""
    token = vercel_token or os.environ.get("VERCEL_TOKEN")
    if not token:
        raise DeployError(
            "Missing Vercel token. Provide vercel_token or set VERCEL_TOKEN env var."
        )
    name = (
        project_name
        or (advertorial.get("product") or {}).get("name")
        or advertorial.get("headline")
        or "advertorial"
    )
    return deploy_to_vercel(
        advertorial,
        project_name=name,
        vercel_token=token,
        team_id=team_id or os.environ.get("VERCEL_TEAM_ID"),
        custom_domain=custom_domain,
    )


def clone_and_publish(
    *,
    url: str,
    product: dict[str, Any],
    slug: Optional[str] = None,
    vercel_token: Optional[str] = None,
    team_id: Optional[str] = None,
    custom_domain: Optional[str] = None,
    save_locally: bool = True,
    request_id: str = "",
) -> dict[str, Any]:
    """End-to-end: clone the page, optionally save it, then deploy to Vercel."""
    cloned = clone(url=url, product=product, request_id=request_id)
    out: dict[str, Any] = {
        "advertorial": cloned.advertorial,
        "usage": cloned.usage,
        "sourceMeta": cloned.source_meta,
    }
    if save_locally:
        out["slug"] = save(cloned.advertorial, slug=slug)
    if vercel_token or os.environ.get("VERCEL_TOKEN"):
        try:
            out["deploy"] = publish(
                advertorial=cloned.advertorial,
                project_name=slug or product.get("name"),
                vercel_token=vercel_token,
                team_id=team_id,
                custom_domain=custom_domain,
            )
        except DeployError as e:
            out["deploy"] = {"ok": False, "error": str(e)}
    return out
