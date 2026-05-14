"""Swipe·Clone MCP server — multi-transport edition.

Exposes all Swipe·Clone operations as MCP tools so any compliant AI agent can
clone, save, and publish advertorials directly.

Tools
-----
  clone_advertorial         fetch a source URL and clone it for a new product
  save_advertorial          persist a cloned advertorial to disk
  publish_advertorial       deploy a saved (or inline) advertorial to Vercel
  clone_and_publish         end-to-end: clone → save → deploy in one call
  list_advertorials         list everything stored locally
  get_advertorial           read one stored advertorial by slug
  delete_advertorial        remove one stored advertorial by slug
  get_render_url            return the local Flask preview URL for a slug

Transport modes
---------------
  stdio (default)          — Claude Desktop, Cursor, any stdio-based client
  http  (streamable-http)  — LangChain, AutoGen, custom HTTP clients, REST callers
  sse                      — legacy SSE clients

Usage
-----
  # stdio (Claude Desktop / Cursor):
  python backend/mcp_server.py

  # HTTP (LangChain / AutoGen / custom agents):
  python backend/mcp_server.py --transport http --port 8000

  # Legacy SSE:
  python backend/mcp_server.py --transport sse --port 8000

Client config snippets
-----------------------
  Claude Desktop / Cursor (mcp.json / claude_desktop_config.json):
    {
      "mcpServers": {
        "swipe-clone": {
          "command": "python",
          "args": ["D:/111_WASABII_111/pj3/backend/mcp_server.py"]
        }
      }
    }

  LangChain (langchain-mcp-adapters, HTTP mode):
    from langchain_mcp_adapters.client import MultiServerMCPClient
    async with MultiServerMCPClient({
        "swipe-clone": {
            "url": "http://localhost:8000/mcp",
            "transport": "streamable_http",
        }
    }) as client:
        tools = client.get_tools()

  LangChain (stdio / subprocess mode):
    from langchain_mcp_adapters.client import MultiServerMCPClient
    async with MultiServerMCPClient({
        "swipe-clone": {
            "command": "python",
            "args": ["D:/111_WASABII_111/pj3/backend/mcp_server.py"],
            "transport": "stdio",
        }
    }) as client:
        tools = client.get_tools()

  Generic HTTP (requests / httpx):
    POST http://localhost:8000/mcp
    Content-Type: application/json
    { "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {} }
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env.local")

# Logging must go to stderr — stdout is the MCP JSON-RPC channel in stdio mode
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-5s %(name)-12s %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stderr,
)
log = logging.getLogger("mcp_server")

from mcp.server.fastmcp import FastMCP  # noqa: E402

from lib import core, storage  # noqa: E402
from lib.core import CloneError  # noqa: E402
from lib.deploy import DeployError  # noqa: E402

mcp = FastMCP(
    "swipe-clone",
    instructions=(
        "Swipe·Clone lets you scrape any advertorial page, rewrite it for a new "
        "product via Claude, save it locally, and optionally deploy it to Vercel. "
        "Typical workflow: clone_advertorial → save_advertorial → publish_advertorial. "
        "For a fully headless single call use clone_and_publish."
    ),
)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def clone_advertorial(
    url: str,
    product_name: str,
    description: str,
    tagline: Optional[str] = None,
    benefits: Optional[list[str]] = None,
    target_audience: Optional[str] = None,
    button_label: Optional[str] = None,
    button_url: Optional[str] = None,
    image_hint: Optional[str] = None,
) -> dict[str, Any]:
    """Fetch a source advertorial URL and clone it for a NEW product using Claude.

    Args:
        url: The advertorial page to scrape and clone (e.g. "https://example.com/ad").
        product_name: Name of the NEW product to clone the page for.
        description: Short product description (1-3 sentences) used as Claude context.
        tagline: Optional one-line tagline / USP for the new product.
        benefits: Optional list of bullet-point benefits for the new product.
        target_audience: Who the product is for (e.g. "women 35-55 with joint pain").
        button_label: CTA button text (default: "Get Started").
        button_url: URL the CTA button should point to.
        image_hint: Keyword describing the hero image (e.g. "woman jogging at sunrise").

    Returns:
        ok: True on success.
        advertorial: Full cloned advertorial dict (customHtml contains the page HTML).
        usage: Token counts and estimated USD cost.
        sourceMeta: Site name, title, and byte size of the cleaned source.

    Raises (returned as ok=False dicts):
        fetch  — could not download or parse the source URL.
        claude — Claude API error or timeout.
        parse  — could not extract HTML from Claude's response.
    """
    product = {
        "name": product_name,
        "description": description,
        "tagline": tagline,
        "benefits": benefits or [],
        "targetAudience": target_audience,
        "buttonLabel": button_label,
        "buttonUrl": button_url,
        "imageHint": image_hint,
    }
    try:
        result = core.clone(url=url, product=product)
    except CloneError as e:
        log.error("clone_advertorial failed stage=%s: %s", e.stage, e)
        return {"ok": False, "error": str(e), "stage": e.stage}
    except Exception as e:
        log.exception("clone_advertorial unexpected error")
        return {"ok": False, "error": str(e), "stage": "unknown"}
    return {
        "ok": True,
        "advertorial": result.advertorial,
        "usage": result.usage,
        "sourceMeta": result.source_meta,
    }


@mcp.tool()
def save_advertorial(
    advertorial: dict[str, Any],
    slug: Optional[str] = None,
) -> dict[str, Any]:
    """Persist a cloned advertorial to disk as JSON.

    Args:
        advertorial: The advertorial dict returned by clone_advertorial.
        slug: Optional URL-safe identifier. Auto-generated from headline if omitted.

    Returns:
        ok: True on success.
        slug: The assigned URL-safe identifier.
        previewUrl: Local Flask preview path (/p/<slug>).
    """
    try:
        final = core.save(advertorial, slug=slug)
    except Exception as e:
        log.exception("save_advertorial failed")
        return {"ok": False, "error": str(e)}
    log.info("save_advertorial slug=%s", final)
    return {"ok": True, "slug": final, "previewUrl": f"/p/{final}"}


@mcp.tool()
def publish_advertorial(
    vercel_token: str,
    slug: Optional[str] = None,
    advertorial: Optional[dict[str, Any]] = None,
    project_name: Optional[str] = None,
    custom_domain: Optional[str] = None,
    team_id: Optional[str] = None,
) -> dict[str, Any]:
    """Deploy a saved (by slug) or inline advertorial to Vercel as a static site.

    Args:
        vercel_token: Vercel personal access token. Falls back to VERCEL_TOKEN env var.
        slug: Slug of a previously saved advertorial (used if advertorial is omitted).
        advertorial: Inline advertorial dict (use instead of slug for unsaved pages).
        project_name: Vercel project name (defaults to slug).
        custom_domain: Optionally assign a custom domain after deploy.
        team_id: Vercel team ID for team-owned projects.

    Returns:
        ok: True on success.
        url: The deployed Vercel URL.
        Additional Vercel deployment metadata.
    """
    ad = advertorial
    if not ad and slug:
        ad = storage.load_advertorial(slug)
        if not ad:
            return {"ok": False, "error": f"No saved advertorial with slug={slug!r}"}
    if not ad:
        return {"ok": False, "error": "Provide either 'advertorial' or 'slug'"}
    try:
        result = core.publish(
            advertorial=ad,
            project_name=project_name or slug,
            vercel_token=vercel_token,
            team_id=team_id,
            custom_domain=custom_domain,
        )
    except DeployError as e:
        log.error("publish_advertorial failed: %s", e)
        return {"ok": False, "error": str(e)}
    except Exception as e:
        log.exception("publish_advertorial unexpected error")
        return {"ok": False, "error": str(e)}
    return result


@mcp.tool()
def clone_and_publish(
    url: str,
    product_name: str,
    description: str,
    tagline: Optional[str] = None,
    benefits: Optional[list[str]] = None,
    button_label: Optional[str] = None,
    button_url: Optional[str] = None,
    vercel_token: Optional[str] = None,
    slug: Optional[str] = None,
    custom_domain: Optional[str] = None,
    team_id: Optional[str] = None,
    save_locally: bool = True,
) -> dict[str, Any]:
    """End-to-end headless clone: scrape URL, rewrite for new product, save, and deploy.

    Combines clone_advertorial + save_advertorial + publish_advertorial in one call.
    Ideal for fully automated or CLI/agent workflows.

    Args:
        url: Advertorial page to clone.
        product_name: Name of the new product.
        description: 1-3 sentence product description.
        tagline: One-line tagline / USP.
        benefits: List of bullet-point benefits.
        button_label: CTA button text.
        button_url: CTA button destination URL.
        vercel_token: Vercel token for deploy. If omitted the deploy step is skipped.
        slug: Override the auto-generated slug.
        custom_domain: Custom domain to assign after deploy.
        team_id: Vercel team ID.
        save_locally: Whether to persist the advertorial to disk (default True).

    Returns:
        ok: True on success.
        advertorial: The cloned advertorial dict.
        slug: Assigned slug (if saved locally).
        deployUrl: Live Vercel URL (if deployed).
        usage: Token + cost data from Claude.
    """
    product = {
        "name": product_name,
        "description": description,
        "tagline": tagline,
        "benefits": benefits or [],
        "buttonLabel": button_label,
        "buttonUrl": button_url,
    }
    try:
        result = core.clone_and_publish(
            url=url,
            product=product,
            slug=slug,
            vercel_token=vercel_token,
            team_id=team_id,
            custom_domain=custom_domain,
            save_locally=save_locally,
        )
    except CloneError as e:
        log.error("clone_and_publish failed stage=%s: %s", e.stage, e)
        return {"ok": False, "error": str(e), "stage": e.stage}
    except Exception as e:
        log.exception("clone_and_publish unexpected error")
        return {"ok": False, "error": str(e), "stage": "unknown"}
    return {"ok": True, **result}


@mcp.tool()
def list_advertorials() -> list[dict[str, Any]]:
    """List every advertorial saved to disk.

    Returns a list of summary dicts (slug, headline, savedAt, sourceUrl).
    """
    return storage.list_advertorials()


@mcp.tool()
def get_advertorial(slug: str) -> dict[str, Any]:
    """Load a saved advertorial by its slug.

    Args:
        slug: The URL-safe identifier assigned when the advertorial was saved.

    Returns:
        ok: True on success.
        advertorial: Full advertorial dict including customHtml.
    """
    ad = storage.load_advertorial(slug)
    if not ad:
        return {"ok": False, "error": f"No advertorial found with slug={slug!r}"}
    return {"ok": True, "advertorial": ad}


@mcp.tool()
def delete_advertorial(slug: str) -> dict[str, Any]:
    """Remove a saved advertorial by slug.

    Args:
        slug: The slug of the advertorial to delete.

    Returns:
        ok: True if deleted, False if not found.
    """
    ok = storage.delete_advertorial(slug)
    if not ok:
        return {"ok": False, "error": f"No advertorial found with slug={slug!r}"}
    return {"ok": True}


@mcp.tool()
def get_render_url(slug: str) -> dict[str, Any]:
    """Return the local Flask preview URL for a saved advertorial.

    Useful for opening the rendered page in a browser or passing to a browser tool.

    Args:
        slug: Slug of the saved advertorial.

    Returns:
        ok: True.
        url: Full preview URL (e.g. http://localhost:5000/p/<slug>).
    """
    port = os.environ.get("PORT", "5000")
    return {"ok": True, "url": f"http://localhost:{port}/p/{slug}"}


@mcp.tool()
def get_usage_guide() -> dict[str, Any]:
    """Return a full usage guide for this MCP server — tools, workflows, and client config.

    Call this first if you are unsure how to use Swipe·Clone or which tools to call.
    Compatible with Claude, LangChain, AutoGen, CrewAI, OpenAI Agents, and any
    MCP-compliant client.

    Returns:
        guide: Markdown-formatted usage guide (tools, workflows, client configs).
    """
    port_flask = os.environ.get("PORT", "5000")
    port_mcp = os.environ.get("MCP_PORT", "8000")
    guide = f"""# Swipe·Clone MCP — Usage Guide

## Tools at a glance

| Tool | What it does |
|------|-------------|
| clone_advertorial | Scrape a URL and rewrite it for a new product via Claude |
| save_advertorial | Persist a cloned advertorial to disk |
| publish_advertorial | Deploy to Vercel as a static site |
| clone_and_publish | One-shot end-to-end (clone → save → deploy) |
| list_advertorials | List all saved advertorials |
| get_advertorial | Fetch one advertorial by slug |
| delete_advertorial | Remove one advertorial by slug |
| get_render_url | Get local Flask preview URL for a slug |
| get_usage_guide | This guide |

## Typical workflow (step-by-step)

```
1. clone_advertorial(url, product_name, description, ...)
   → returns {{ advertorial, usage, sourceMeta }}

2. save_advertorial(advertorial)
   → returns {{ slug, previewUrl }}

3. publish_advertorial(vercel_token, slug=slug)
   → returns {{ url: "https://..." }}
```

For a single headless call use clone_and_publish instead of steps 1-3.

## Preview saved pages

Flask serves saved pages at: http://localhost:{port_flask}/p/<slug>
Or call get_render_url(slug) to get the URL programmatically.

## Client configuration

### Claude Desktop / Cursor (stdio)
```json
{{
  "mcpServers": {{
    "swipe-clone": {{
      "command": "python",
      "args": ["<path-to>/backend/mcp_server.py"],
      "env": {{ "ANTHROPIC_API_KEY": "<key>" }}
    }}
  }}
}}
```

### LangChain — langchain-mcp-adapters (HTTP)
```python
from langchain_mcp_adapters.client import MultiServerMCPClient
async with MultiServerMCPClient({{
    "swipe-clone": {{
        "url": "http://localhost:{port_mcp}/mcp",
        "transport": "streamable_http",
    }}
}}) as client:
    tools = client.get_tools()
```

### LangChain — stdio subprocess
```python
async with MultiServerMCPClient({{
    "swipe-clone": {{
        "command": "python",
        "args": ["<path-to>/backend/mcp_server.py"],
        "transport": "stdio",
    }}
}}) as client:
    tools = client.get_tools()
```

### AutoGen / CrewAI / custom HTTP (JSON-RPC POST)
```
POST http://localhost:{port_mcp}/mcp
Content-Type: application/json
{{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{{"name":"list_advertorials","arguments":{{}}}}}}
```

### OpenAI Agents SDK
```python
from agents.mcp import MCPServerStreamableHttp
server = MCPServerStreamableHttp(url="http://localhost:{port_mcp}/mcp")
```

## Start the server

| Mode | Command |
|------|---------|
| stdio (default) | python mcp_server.py |
| HTTP (LangChain etc.) | python mcp_server.py --transport http --port {port_mcp} |
| Legacy SSE | python mcp_server.py --transport sse --port {port_mcp} |

Env-var overrides: MCP_TRANSPORT, MCP_HOST, MCP_PORT
"""
    return {"ok": True, "guide": guide}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Swipe·Clone MCP server",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python mcp_server.py                         # stdio (Claude Desktop / Cursor)\n"
            "  python mcp_server.py --transport http        # HTTP on :8000 (LangChain etc.)\n"
            "  python mcp_server.py --transport sse         # legacy SSE on :8000\n"
            "  python mcp_server.py --transport http --port 9000 --host 127.0.0.1\n"
        ),
    )
    p.add_argument(
        "--transport",
        choices=["stdio", "http", "sse"],
        default=os.environ.get("MCP_TRANSPORT", "stdio"),
        help="Transport protocol (default: stdio). Set MCP_TRANSPORT env var to override.",
    )
    p.add_argument(
        "--host",
        default=os.environ.get("MCP_HOST", "0.0.0.0"),
        help="Bind host for http/sse transports (default: 0.0.0.0).",
    )
    p.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MCP_PORT", "8000")),
        help="Bind port for http/sse transports (default: 8000).",
    )
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()

    if args.transport == "stdio":
        log.info("Starting swipe-clone MCP server (stdio)")
        mcp.run(transport="stdio")

    elif args.transport == "http":
        log.info(
            "Starting swipe-clone MCP server (streamable-http) on %s:%d",
            args.host, args.port,
        )
        mcp.run(transport="streamable-http", host=args.host, port=args.port)

    elif args.transport == "sse":
        log.info(
            "Starting swipe-clone MCP server (sse) on %s:%d",
            args.host, args.port,
        )
        mcp.run(transport="sse", host=args.host, port=args.port)
