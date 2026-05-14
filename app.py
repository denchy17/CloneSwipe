"""Swipe·Clone Flask backend.

Single backend service exposing:
  POST /api/clone               — fetch + clone a source URL with Claude
  POST /api/save                — persist a cloned advertorial
  POST /api/publish             — deploy a cloned advertorial to Vercel
  POST /api/clone-and-publish   — one-shot end-to-end (clone → save → deploy)
  GET  /api/sites               — list saved advertorials
  GET  /api/sites/<slug>        — fetch a saved advertorial as JSON
  DELETE /api/sites/<slug>      — remove a saved advertorial
  GET  /p/<slug>                — render a saved advertorial as raw HTML

All endpoints emit detailed logs to stdout. No UI lives here — that's `frontend/`.
"""

from __future__ import annotations

import logging
import os
import secrets
import sys
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request

# Load .env.local from this directory before importing any module that reads env
load_dotenv(Path(__file__).resolve().parent / ".env.local")

from lib import core, storage  # noqa: E402  (import after env load)
from lib.core import CloneError  # noqa: E402
from lib.deploy import DeployError  # noqa: E402
from lib.render import render_advertorial_html  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-5s %(name)-12s %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stdout,
)
log = logging.getLogger("app")

app = Flask(__name__)

cors_origins_env = os.environ.get("CORS_ORIGINS", "").strip()
_allowed_origins: list[str] = (
    [o.strip() for o in cors_origins_env.split(",") if o.strip()]
    if cors_origins_env
    else []  # empty → allow all origins
)


class _CORSMiddleware:
    """WSGI-level CORS middleware.

    Wrapping at WSGI layer guarantees CORS headers are added even for
    Flask's automatic OPTIONS responses (which bypass before/after_request).
    """

    _ALLOW_HEADERS = "Content-Type, Authorization"
    _ALLOW_METHODS = "GET, POST, DELETE, OPTIONS"

    def __init__(self, wsgi_app: Any, allowed: list[str]) -> None:
        self._app = wsgi_app
        self._allowed = allowed

    def _origin_header(self, environ: dict[str, Any]) -> str:
        origin = environ.get("HTTP_ORIGIN", "")
        if not self._allowed or origin in self._allowed:
            return origin or "*"
        return self._allowed[0]

    def __call__(self, environ: dict[str, Any], start_response: Any) -> Any:
        if environ.get("REQUEST_METHOD") == "OPTIONS":
            origin = self._origin_header(environ)
            headers = [
                ("Access-Control-Allow-Origin", origin),
                ("Access-Control-Allow-Headers", self._ALLOW_HEADERS),
                ("Access-Control-Allow-Methods", self._ALLOW_METHODS),
                ("Access-Control-Max-Age", "86400"),
                ("Content-Length", "0"),
            ]
            start_response("204 No Content", headers)
            return [b""]

        def _add_cors(status: str, headers: list[tuple[str, str]], exc_info: Any = None) -> Any:
            origin = self._origin_header(environ)
            extra = [
                ("Access-Control-Allow-Origin", origin),
                ("Access-Control-Allow-Headers", self._ALLOW_HEADERS),
                ("Access-Control-Allow-Methods", self._ALLOW_METHODS),
            ]
            # avoid duplicating headers Flask already set
            existing_keys = {h[0].lower() for h in headers}
            headers = headers + [h for h in extra if h[0].lower() not in existing_keys]
            return start_response(status, headers, exc_info)

        return self._app(environ, _add_cors)


app.wsgi_app = _CORSMiddleware(app.wsgi_app, _allowed_origins)  # type: ignore[assignment]

# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _req_id() -> str:
    return secrets.token_hex(3)


def _err(message: str, status: int = 400, **extra) -> tuple[Response, int]:
    payload = {"ok": False, "error": message, **extra}
    return jsonify(payload), status


# --------------------------------------------------------------------------- #
# routes
# --------------------------------------------------------------------------- #


@app.get("/health")
def health() -> Response:
    return jsonify({"ok": True, "service": "swipe-clone-backend"})


@app.post("/api/clone")
def api_clone() -> Response:
    """Body: { url: str, product: dict } -> { ok, advertorial, usage, sourceMeta }"""
    rid = _req_id()
    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    product = body.get("product") or {}

    log.info("[/api/clone %s] received url=%s product=%s", rid, url, product.get("name"))

    try:
        result = core.clone(url=url, product=product, request_id=rid)
    except CloneError as e:
        log.error("[/api/clone %s] ✗ stage=%s — %s", rid, e.stage, e)
        return _err(str(e), status=502, stage=e.stage)
    except Exception as e:
        log.exception("[/api/clone %s] ✗ unexpected", rid)
        return _err(str(e), status=500, stage="unknown")

    return jsonify({
        "ok": True,
        "advertorial": result.advertorial,
        "usage": result.usage,
        "sourceMeta": result.source_meta,
    })


@app.post("/api/save")
def api_save() -> Response:
    """Body: { advertorial: dict, slug?: str } -> { ok, slug, previewUrl }"""
    rid = _req_id()
    body = request.get_json(silent=True) or {}
    ad = body.get("advertorial")
    slug = body.get("slug")
    if not ad or not ad.get("headline"):
        return _err("Missing advertorial.headline")
    try:
        final = core.save(ad, slug=slug)
    except Exception as e:
        log.exception("[/api/save %s] ✗", rid)
        return _err(str(e), status=500)
    log.info("[/api/save %s] ✓ slug=%s", rid, final)
    return jsonify({"ok": True, "slug": final, "previewUrl": f"/p/{final}"})


@app.post("/api/publish")
def api_publish() -> Response:
    """Body: { advertorial?: dict, slug?: str, vercelToken: str, projectName?: str,
             customDomain?: str, teamId?: str } -> { ok, url, ... }

    You can supply either an inline `advertorial` or a saved `slug`.
    """
    rid = _req_id()
    body = request.get_json(silent=True) or {}
    ad = body.get("advertorial")
    slug = body.get("slug")

    if not ad and slug:
        ad = storage.load_advertorial(slug)
        if not ad:
            return _err(f"No saved advertorial with slug={slug!r}", status=404)
    if not ad:
        return _err("Provide either 'advertorial' or 'slug'")

    log.info(
        "[/api/publish %s] project=%s customDomain=%s",
        rid, body.get("projectName") or slug, body.get("customDomain"),
    )
    try:
        result = core.publish(
            advertorial=ad,
            project_name=body.get("projectName") or slug,
            vercel_token=body.get("vercelToken"),
            team_id=body.get("teamId"),
            custom_domain=body.get("customDomain"),
        )
    except DeployError as e:
        log.error("[/api/publish %s] ✗ %s", rid, e)
        return _err(str(e), status=502)
    except Exception as e:
        log.exception("[/api/publish %s] ✗ unexpected", rid)
        return _err(str(e), status=500)
    return jsonify(result)


@app.post("/api/clone-and-publish")
def api_clone_and_publish() -> Response:
    """Body: { url, product, vercelToken?, slug?, customDomain?, teamId?, saveLocally?(=true) }

    Truly-headless one-shot: clones the URL, optionally saves locally, and
    optionally deploys to Vercel (when a token is provided). Designed for CLI
    or AI-agent use.
    """
    rid = _req_id()
    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    product = body.get("product") or {}

    log.info(
        "[/api/clone-and-publish %s] url=%s product=%s deploy=%s",
        rid, url, product.get("name"), bool(body.get("vercelToken")),
    )
    try:
        result = core.clone_and_publish(
            url=url,
            product=product,
            slug=body.get("slug"),
            vercel_token=body.get("vercelToken"),
            team_id=body.get("teamId"),
            custom_domain=body.get("customDomain"),
            save_locally=bool(body.get("saveLocally", True)),
            request_id=rid,
        )
    except CloneError as e:
        log.error("[/api/clone-and-publish %s] ✗ stage=%s — %s", rid, e.stage, e)
        return _err(str(e), status=502, stage=e.stage)
    except Exception as e:
        log.exception("[/api/clone-and-publish %s] ✗ unexpected", rid)
        return _err(str(e), status=500)
    return jsonify({"ok": True, **result})


@app.get("/api/sites")
def api_list_sites() -> Response:
    return jsonify({"ok": True, "sites": storage.list_advertorials()})


@app.get("/api/sites/<slug>")
def api_get_site(slug: str) -> Response:
    ad = storage.load_advertorial(slug)
    if not ad:
        return _err("Not found", status=404)
    return jsonify({"ok": True, "advertorial": ad})


@app.delete("/api/sites/<slug>")
def api_delete_site(slug: str) -> Response:
    ok = storage.delete_advertorial(slug)
    if not ok:
        return _err("Not found", status=404)
    return jsonify({"ok": True})


@app.get("/p/<slug>")
def preview_page(slug: str) -> Response:
    """Serves a saved advertorial as raw HTML (for sharing / open in browser)."""
    ad = storage.load_advertorial(slug)
    if not ad:
        return Response(
            "<!doctype html><html><body><h1>404</h1><p>No advertorial saved with that slug.</p></body></html>",
            status=404,
            content_type="text/html; charset=utf-8",
        )
    html = render_advertorial_html(ad)
    return Response(html, content_type="text/html; charset=utf-8")


# --------------------------------------------------------------------------- #
# entrypoint
# --------------------------------------------------------------------------- #

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    log.info("Swipe·Clone backend listening on http://localhost:%d", port)
    log.info("CORS: %s", _allowed_origins if _allowed_origins else "* (all origins)")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
