# Swipe·Clone — AI Agent Guide

This file is read automatically by AI coding agents (Cursor, Claude, Copilot,
LangChain agents, AutoGen, CrewAI, OpenAI Agents SDK, etc.) to understand how
to work with this backend and its MCP server.

---

## What this backend does

Swipe·Clone is a Flask backend + MCP server that:
1. **Clones** any advertorial page by scraping it and rewriting it for a new product via Claude.
2. **Saves** the result as JSON on disk.
3. **Publishes** it to Vercel as a static site.

---

## MCP server — quick start

The MCP server at `mcp_server.py` exposes all operations as tools any agent can call.

### Start

```bash
# stdio — for Claude Desktop, Cursor, any stdio MCP client
python mcp_server.py

# HTTP — for LangChain, AutoGen, CrewAI, REST callers
python mcp_server.py --transport http --port 8000

# Legacy SSE
python mcp_server.py --transport sse --port 8000
```

Environment overrides (alternative to CLI flags):
```ini
MCP_TRANSPORT=http    # stdio | http | sse
MCP_HOST=0.0.0.0
MCP_PORT=8000
```

### Discover tools at runtime

Call `get_usage_guide()` from any connected agent to get the full guide:
```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_usage_guide","arguments":{}}}
```

---

## Client configuration

### Claude Desktop / Cursor

```json
{
  "mcpServers": {
    "swipe-clone": {
      "command": "python",
      "args": ["<absolute-path>/backend/mcp_server.py"],
      "env": { "ANTHROPIC_API_KEY": "<your-key>" }
    }
  }
}
```

### LangChain (`langchain-mcp-adapters`)

```python
from langchain_mcp_adapters.client import MultiServerMCPClient

# HTTP mode (server must be running with --transport http)
async with MultiServerMCPClient({
    "swipe-clone": {
        "url": "http://localhost:8000/mcp",
        "transport": "streamable_http",
    }
}) as client:
    tools = client.get_tools()

# stdio / subprocess mode (no separate server process needed)
async with MultiServerMCPClient({
    "swipe-clone": {
        "command": "python",
        "args": ["<absolute-path>/backend/mcp_server.py"],
        "transport": "stdio",
    }
}) as client:
    tools = client.get_tools()
```

### AutoGen

```python
from autogen_ext.tools.mcp import MCPToolAdapter, StdioServerParams

params = StdioServerParams(
    command="python",
    args=["<absolute-path>/backend/mcp_server.py"],
)
tools = await MCPToolAdapter.from_server_params(params)
```

### CrewAI

```python
from crewai_tools import MCPServerAdapter

adapter = MCPServerAdapter(
    command="python",
    args=["<absolute-path>/backend/mcp_server.py"],
)
tools = adapter.get_tools()
```

### OpenAI Agents SDK

```python
from agents.mcp import MCPServerStreamableHttp, MCPServerStdio

# HTTP mode
server = MCPServerStreamableHttp(url="http://localhost:8000/mcp")

# stdio mode
server = MCPServerStdio(command="python", args=["<path>/backend/mcp_server.py"])
```

### Generic JSON-RPC over HTTP

```bash
# List available tools
curl -X POST http://localhost:8000/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'

# Call a tool
curl -X POST http://localhost:8000/mcp \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
    "params": { "name": "list_advertorials", "arguments": {} }
  }'
```

---

## Available MCP tools

| Tool | Description |
|------|-------------|
| `clone_advertorial` | Scrape a URL and rewrite it for a new product via Claude |
| `save_advertorial` | Persist a cloned advertorial to disk |
| `publish_advertorial` | Deploy to Vercel as a static site |
| `clone_and_publish` | One-shot end-to-end: clone → save → deploy |
| `list_advertorials` | List all saved advertorials |
| `get_advertorial` | Fetch one advertorial by slug |
| `delete_advertorial` | Remove one advertorial by slug |
| `get_render_url` | Get local Flask preview URL for a slug |
| `get_usage_guide` | Returns this guide as a string (callable by any agent) |

---

## Typical workflow

```
1. clone_advertorial(url, product_name, description)
   → { advertorial, usage, sourceMeta }

2. save_advertorial(advertorial)
   → { slug, previewUrl }

3. publish_advertorial(vercel_token, slug=slug)
   → { url: "https://..." }
```

Or use `clone_and_publish` for all three steps in one call.

---

## REST API (Flask)

The Flask server (`python app.py`, default port 5000) exposes the same operations
over HTTP for non-MCP integrations:

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/clone` | Clone a URL |
| POST | `/api/save` | Save an advertorial |
| POST | `/api/publish` | Publish to Vercel |
| POST | `/api/clone-and-publish` | One-shot end-to-end |
| GET | `/api/sites` | List saved advertorials |
| GET | `/api/sites/<slug>` | Fetch one advertorial |
| DELETE | `/api/sites/<slug>` | Delete one advertorial |
| GET | `/p/<slug>` | Render as HTML (browser preview) |
| GET | `/health` | Health check |

---

## Environment variables

Set in `backend/.env.local`:

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | Yes | — | Claude API key |
| `PORT` | No | `5000` | Flask server port |
| `VERCEL_TOKEN` | No | — | Default Vercel deploy token |
| `VERCEL_TEAM_ID` | No | — | Default Vercel team ID |
| `CORS_ORIGINS` | No | `*` | Comma-separated allowed origins |
| `MCP_TRANSPORT` | No | `stdio` | MCP transport mode |
| `MCP_HOST` | No | `0.0.0.0` | MCP server bind host |
| `MCP_PORT` | No | `8000` | MCP server bind port |
| `CLAUDE_MODEL` | No | `claude-sonnet-4-6` | Claude model override |

---

## Install

```bash
cd backend
pip install -r requirements.txt
```
