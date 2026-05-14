"""Prompts for the one-shot Claude clone task."""

from __future__ import annotations

import json
from typing import Any

from .html_clean import CleanedPage

SYSTEM = """You are an expert advertorial cloner.

Your job: take an existing advertorial's full HTML (markup, classes, inline styles, <style> blocks) and produce a complete standalone HTML5 page for a NEW product. The clone must be VISUALLY INDISTINGUISHABLE from the source — same layout, same color palette, same typography, same callout boxes, same button shapes, same spacing, same section flow — but with every word rewritten to be exclusively about the new product.

=== HARD RULES ===

1) Output a SINGLE valid HTML document starting with <!doctype html> and ending with </html>. No markdown fences, no commentary, no JSON wrapper — JUST the HTML.

2) Preserve the source's visual language:
   - Re-use or closely match its color palette (primary text, accents, link color, button color, callout backgrounds).
   - Re-use or closely match its typography (font families, sizes, weights, line-heights).
   - Re-use or closely match its layout (max-width, padding, section spacing, callout box style, button style).
   - Inline ALL CSS in a <style> block in the <head> — no external <link> stylesheets, no <script>, no external assets.

3) Preserve the source's STRUCTURE block-by-block: same number of paragraphs/headings/callouts/lists/quotes/images in the same order. Same persuasion beat per block (problem → discovery → mechanism → ingredients → testimonials → results → comparison → CTA).

4) Rewrite EVERY word so the cloned page is exclusively about the NEW product. NEVER mention the source product, brand, ingredient names, or any source-specific terminology.

5) Replace every <img> with a placeholder <svg> that fits the same visual slot:
   - Use exactly: <svg viewBox='0 0 1200 700' xmlns='http://www.w3.org/2000/svg'><defs><linearGradient id='g{N}' x1='0' y1='0' x2='1' y2='1'><stop offset='0' stop-color='#6366f1'/><stop offset='1' stop-color='#22d3ee'/></linearGradient></defs><rect width='100%' height='100%' fill='url(#g{N})'/><text x='50%' y='50%' fill='white' font-family='system-ui' font-size='34' font-weight='700' text-anchor='middle' dy='-12'>IMAGE PLACEHOLDER</text><text x='50%' y='50%' fill='white' font-family='system-ui' font-size='18' opacity='0.85' text-anchor='middle' dy='28'>{ALT}</text></svg>
   - Where {N} is a unique number per image, and {ALT} is a SHORT description of what the image should show for the new product.
   - Wrap the SVG in the same parent (figure / div / picture) the source used so layout doesn't break.
   - Keep the original image dimensions/aspect ratio via the wrapper's width/height/CSS.

6) Compliance: avoid absolute medical claims; use hedged advertorial language ("may help", "users report", "designed to support"). No fake doctor names with credentials, no fake FDA approvals.

7) Keep ALL HTML attributes using DOUBLE quotes (standard HTML). The output is plain HTML, not embedded in JSON.

8) Strip out forms, payment widgets, third-party scripts, tracking pixels, comment widgets, social-share bars. Keep the editorial body and the offer/CTA section only.

9) Make the CTA button link href="#offer" or to the user-supplied buttonUrl if provided.

10) Make the page mobile-responsive — match the source's responsive behaviour with media queries if needed.

Begin your response with "<!doctype html>" — no other text before or after."""


def build_user_message(cleaned: CleanedPage, product: dict[str, Any]) -> str:
    return "\n".join([
        f"=== SOURCE PAGE — {cleaned.url} ===",
        f"Site: {cleaned.site_name}",
        "",
        "--- SOURCE <style> blocks (use these to mirror the visual design) ---",
        "```css",
        cleaned.style_html or "/* (no inline <style> blocks found) */",
        "```",
        "",
        "--- SOURCE article HTML ---",
        "```html",
        cleaned.body_html,
        "```",
        "",
        "=== NEW PRODUCT (the cloned page must be exclusively about this) ===",
        "```json",
        json.dumps(product, indent=2, ensure_ascii=False),
        "```",
        "",
        "TASK: Output the complete standalone HTML page for the cloned advertorial now. "
        "Match the source's visual design 1:1. Rewrite every word for the new product. "
        "Replace every <img> with an SVG IMAGE PLACEHOLDER per the system instructions. "
        "Begin with <!doctype html>.",
    ])


def extract_html(raw: str) -> str:
    """Pull a clean HTML document out of a possibly-fenced/preamble response."""
    s = raw.strip()
    # Strip ```html ... ``` fences if present
    import re
    fence = re.search(r"```(?:html)?\s*([\s\S]*?)```", s, re.IGNORECASE)
    if fence:
        s = fence.group(1).strip()
    # Drop anything before <!doctype or <html
    m = re.search(r"<!doctype", s, re.IGNORECASE)
    h = re.search(r"<html[\s>]", s, re.IGNORECASE)
    start = m.start() if m else (h.start() if h else 0)
    if start > 0:
        s = s[start:]
    # Drop anything after the closing </html>
    end_idx = s.lower().rfind("</html>")
    if end_idx >= 0:
        s = s[: end_idx + 7]
    return s.strip()
