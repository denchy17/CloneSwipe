# Swipe·Clone — Backend (Flask + MCP)

Flask service that fetches an advertorial URL, sends the cleaned HTML to
Claude, and produces a complete standalone HTML clone for a new product.
The same code is also exposed over MCP for AI agents.

```
backend/
├── app.py               Flask app — REST endpoints
├── mcp_server.py        MCP server (stdio) — same operations as tools
├── lib/
│   ├── claude.py        Anthropic /v1/messages client (logging, timeouts, $cost)
│   ├── html_clean.py    BeautifulSoup-based source page cleaner
│   ├── prompt.py        System prompt + user message builder
│   ├── storage.py       JSON file storage (DATA_DIR)
│   ├── deploy.py        Vercel deploy client
│   ├── render.py        Renders advertorial → HTML (customHtml passthrough)
│   └── core.py          High-level operations: clone / save / publish
├── data/sites/          Saved advertorials (one .json per slug)
├── requirements.txt
└── .env.local           ANTHROPIC_API_KEY, CLAUDE_MODEL, PORT, …
```

---

## Setup

```bash
python -m pip install -r requirements.txt
```

Edit `.env.local`:

```ini
ANTHROPIC_API_KEY=sk-ant-…
# Optional:
CLAUDE_MODEL=claude-sonnet-4-6     # default
PORT=5000                          # default
CORS_ORIGINS=http://localhost:3000 # default; comma-separated for multiple
VERCEL_TOKEN=                      # only needed for /api/publish
VERCEL_TEAM_ID=                    # optional
```

Run:

```bash
python app.py
# Swipe·Clone backend listening on http://localhost:5000
```

---

## REST API

All endpoints accept and return JSON. Errors look like
`{"ok": false, "error": "...", "stage": "fetch|claude|validate|unknown"}`.

### `POST /api/clone`

Fetch + clone a source URL with Claude.

```jsonc
// request
{
  "url": "https://try.nooro-us.com/review-95",
  "product": {
    "name": "MyPatch",                 // required
    "tagline": "Worn daily",           // optional
    "description": "Targets fat …",    // recommended
    "benefits": ["Discreet", "No pills"],
    "targetAudience": "Adults 30+",    // optional
    "buttonLabel": "Order Now",        // optional
    "buttonUrl": "https://example.com",
    "imageHint": "patch on lower abdomen"
  }
}
```

Response:

```jsonc
{
  "ok": true,
  "advertorial": {
    "headline": "MyPatch",
    "customHtml": "<!doctype html>…",   // ← the full standalone clone
    "meta":   { "sourceUrl": "…", "siteName": "…" },
    "product": { … }
  },
  "usage":      { "model": "claude-sonnet-4-6", "totalTokens": 58264, "cost": { "totalUsd": 0.37, … } },
  "sourceMeta": { "siteName": "try.nooro-us.com", "title": "nooro Foot Massager", "bytes": 106286 }
}
```

### `POST /api/save`

```jsonc
// request
{ "advertorial": { … }, "slug": "my-patch" /* optional */ }
// response
{ "ok": true, "slug": "my-patch", "previewUrl": "/p/my-patch" }
```

### `POST /api/publish`  *(separate endpoint)*

Deploy a saved or inline advertorial to Vercel.

```jsonc
// request — provide either `slug` (load from disk) OR inline `advertorial`
{
  "slug": "my-patch",
  "vercelToken": "vc_xxx",       // required (or set VERCEL_TOKEN env var)
  "projectName": "my-patch",     // optional, defaults to product name / slug
  "customDomain": "my.example.com",  // optional
  "teamId": "team_xxx"           // optional
}
// response
{
  "ok": true,
  "url": "https://my-patch-xxxxx.vercel.app",
  "deploymentId": "dpl_…",
  "domain": { "name": "my.example.com", "status": "pending-verification" }
}
```

### `POST /api/clone-and-publish`  *(headless one-shot)*

Clones, saves and (if a token is provided) deploys, all in one call.

```jsonc
// request
{
  "url": "https://try.nooro-us.com/review-95",
  "product": { "name": "MyPatch", "description": "…" },
  "slug": "mypatch",                  // optional
  "saveLocally": true,                // optional, default true
  "vercelToken": "vc_xxx",            // optional — skip deploy if absent
  "customDomain": "mypatch.example.com"
}
// response
{ "ok": true, "advertorial": {...}, "usage": {...}, "sourceMeta": {...},
  "slug": "mypatch", "deploy": { "ok": true, "url": "…" } }
```

### `GET /api/sites`

```json
{ "ok": true, "sites": [
  { "slug": "mypatch", "headline": "...", "siteName": "...", "sourceUrl": "...",
    "savedAt": "2026-05-14T18:30:00Z", "productName": "MyPatch" }
] }
```

### `GET /api/sites/<slug>` — full saved JSON
### `DELETE /api/sites/<slug>` — remove a saved advertorial
### `GET /p/<slug>` — renders the saved advertorial as raw HTML (open directly in browser)

---

## MCP server

`mcp_server.py` exposes the same operations as MCP tools. Register it in your
agent's config:

```json
{
  "mcpServers": {
    "swipe-clone": {
      "command": "python",
      "args": ["D:/111_WASABII_111/pj3/backend/mcp_server.py"]
    }
  }
}
```

| Tool                  | Notes                                                            |
|-----------------------|------------------------------------------------------------------|
| `clone_advertorial`   | url + flat product fields → `{ advertorial, usage, sourceMeta }` |
| `save_advertorial`    | persists, returns `{ slug, previewUrl }`                         |
| `publish_advertorial` | deploys saved (`slug`) or inline (`advertorial`) to Vercel       |
| `clone_and_publish`   | end-to-end: clone → save → (optional) deploy                     |
| `list_advertorials`   | what's stored locally                                            |
| `get_advertorial`     | load one by slug                                                 |
| `delete_advertorial`  | remove one by slug                                               |
| `get_render_url`      | helper — `http://localhost:PORT/p/<slug>`                        |

The MCP server uses **stdio** transport, so the agent launches it as a
subprocess. Logging goes to stderr, JSON-RPC traffic over stdout.

---

## Design notes

- `lib/core.py` is the single source of truth — Flask routes and MCP tools
  are thin wrappers that call the same `clone()` / `save()` / `publish()`.
- Claude is given the cleaned source HTML (markup, classes, inline styles,
  `<style>` blocks) and asked to output a complete standalone HTML page
  with all `<img>` replaced by SVG placeholders. That's stored as
  `advertorial.customHtml`.
- Token cost is computed per-request from the public Anthropic pricing
  table in `lib/claude.py`.
- All network calls (source fetch, Anthropic, Vercel) have explicit
  timeouts and structured logging — when things fail you always see which
  stage (`fetch` / `claude` / `validate`) blew up.
