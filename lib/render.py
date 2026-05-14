"""Render an Advertorial dict to a complete HTML page.

The clone pipeline always produces a `customHtml` field containing the full
standalone HTML page Claude generated, so the renderer is essentially a
pass-through. The fallback path below builds a minimal page if a stored
advertorial somehow lacks `customHtml`.
"""

from __future__ import annotations

from html import escape as _escape
from typing import Any


def _esc(s: Any) -> str:
    return _escape(str(s) if s is not None else "")


def render_advertorial_html(ad: dict[str, Any]) -> str:
    custom = (ad.get("customHtml") or "").strip()
    if custom:
        return custom

    # Minimal fallback for advertorials without customHtml
    headline = _esc(ad.get("headline", "Untitled"))
    sub = _esc(ad.get("subheadline", ""))
    site = _esc((ad.get("meta") or {}).get("siteName", "Health Today"))
    cta = ad.get("cta") or {}
    btn_label = _esc(cta.get("buttonLabel", "Order Now"))
    btn_url = _esc(cta.get("buttonUrl", "#"))
    benefits_html = ""
    benefits = ((ad.get("product") or {}).get("benefits")) or []
    if benefits:
        items = "".join(f"<li>{_esc(b)}</li>" for b in benefits)
        benefits_html = f"<ul>{items}</ul>"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{headline}</title>
<style>
  body {{ font: 17px/1.65 Georgia, serif; margin: 0; color: #1f2937; }}
  .topbar {{ background:#0b1220; color:#fff; text-align:center; padding:10px; font:700 12px/1 system-ui; letter-spacing:.18em; text-transform:uppercase; }}
  main {{ max-width: 720px; margin: 0 auto; padding: 28px 18px 80px; }}
  h1 {{ font-size: clamp(28px,5vw,42px); line-height:1.18; }}
  .sub {{ color: #374151; font-size: 19px; margin: 0 0 20px; }}
  .cta {{ display:inline-block; background:#dc2626; color:white; padding:14px 26px; border-radius:8px; font:700 16px/1 system-ui; text-decoration:none; }}
</style>
</head>
<body>
<div class="topbar">{site}</div>
<main>
  <h1>{headline}</h1>
  <p class="sub">{sub}</p>
  {benefits_html}
  <p><a class="cta" href="{btn_url}">{btn_label}</a></p>
</main>
</body>
</html>"""
