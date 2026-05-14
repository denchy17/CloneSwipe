"""Fetch + clean a source advertorial page.

Strips obvious noise (scripts, navigation, footer, cookie banners, popups,
comment widgets, tracking pixels) but keeps everything Claude needs to
recreate the visual design: <style> blocks, classes, inline styles and the
article structure itself.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup, Comment, Tag

log = logging.getLogger("html_clean")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

NOISE_SELECTORS = [
    "nav",
    "header > nav",
    "script",
    "noscript",
    "iframe",
    "[class*=cookie i]",
    "[id*=cookie i]",
    "[class*=popup i]",
    "[class*=modal i]",
    "[role=navigation]",
    "[class*=share i]",
    "[class*=social-bar i]",
    "[class*=newsletter i]",
    "[id*=fbcomments i]",
    "[id*=fb-comments i]",
    "[id*=comments i]",
    "[class*=comment-holder i]",
    "[class*=fbcommentslist i]",
    "[class*=fb-comments i]",
    ".fb_iframe_widget",
    ".fb-comments",
    "img[width='1'][height='1']",
    "[hidden]",
]

ARTICLE_SELECTORS = [
    "article", "main", "[role=main]",
    ".article", ".post", ".advertorial",
    ".article-body", ".post-content", ".entry-content",
    ".content", "#content", "#main",
]

# Cap the cleaned page size so it always fits Claude's context comfortably.
MAX_BYTES = 120_000


@dataclass
class CleanedPage:
    url: str
    title: str
    site_name: str
    body_html: str
    style_html: str
    byte_size: int


class FetchError(Exception):
    """Raised when the source URL cannot be fetched."""


def fetch_html(url: str, *, timeout_s: float = 30.0) -> str:
    log.info("[fetch_html] GET %s", url)
    t0 = time.time()
    try:
        res = requests.get(
            url,
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=timeout_s,
            allow_redirects=True,
        )
    except requests.exceptions.Timeout:
        dt = int((time.time() - t0) * 1000)
        msg = f"Source fetch timed out after {dt} ms"
        log.error("[fetch_html] FAIL %s — %s", url, msg)
        raise FetchError(msg)
    except requests.exceptions.RequestException as e:
        dt = int((time.time() - t0) * 1000)
        msg = f"Source fetch failed after {dt} ms: {e}"
        log.error("[fetch_html] FAIL %s — %s", url, msg)
        raise FetchError(msg)
    if res.status_code != 200:
        log.error("[fetch_html] %s → HTTP %d", url, res.status_code)
        raise FetchError(f"Source URL returned HTTP {res.status_code}")
    log.info(
        "[fetch_html] %s → %d, %d bytes in %dms",
        url, res.status_code, len(res.text), int((time.time() - t0) * 1000),
    )
    return res.text


def _pick_article_root(soup: BeautifulSoup) -> Tag:
    candidates: list[tuple[int, Tag]] = []
    for sel in ARTICLE_SELECTORS:
        for el in soup.select(sel):
            text = " ".join(el.get_text(" ").split())
            if len(text) < 200:
                continue
            score = len(text) + len(el.find_all("p")) * 80 + len(el.find_all("img")) * 40
            candidates.append((score, el))
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]
    return soup.body or soup


def fetch_cleaned_for_claude(url: str) -> CleanedPage:
    t0 = time.time()
    html = fetch_html(url)
    # lxml is fastest and most lenient
    soup = BeautifulSoup(html, "lxml")

    title = ""
    og_title = soup.find("meta", attrs={"property": "og:title"})
    if og_title and og_title.get("content"):
        title = og_title["content"]
    elif soup.title and soup.title.string:
        title = soup.title.string
    title = (title or "Untitled").strip()

    site_name = ""
    og_site = soup.find("meta", attrs={"property": "og:site_name"})
    if og_site and og_site.get("content"):
        site_name = og_site["content"]
    site_name = (site_name or urlparse(url).hostname or "").strip()

    # Strip noise — but keep <style> blocks, they're important for Claude
    for sel in NOISE_SELECTORS:
        for el in soup.select(sel):
            el.decompose()

    # Capture <style> blocks before stripping more aggressively
    styles: list[str] = []
    for style_tag in soup.find_all("style"):
        css = (style_tag.string or "").strip()
        if css:
            styles.append(css)

    # Strip HTML comments
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()

    root = _pick_article_root(soup)

    # Drop event handlers & data-* attributes (noise without value to Claude)
    for tag in root.find_all(True):
        attrs = list(tag.attrs.keys())
        for a in attrs:
            la = a.lower()
            if la.startswith("on") or la.startswith("data-"):
                del tag.attrs[a]

    body_html = str(root).strip()
    style_html = "\n\n".join(styles).strip()

    # Truncate to MAX_BYTES (drop CSS first, then truncate body)
    total = len(body_html) + len(style_html)
    if total > MAX_BYTES:
        if len(style_html) > MAX_BYTES // 4:
            style_html = style_html[: MAX_BYTES // 4] + "\n/* …truncated */"
        total = len(body_html) + len(style_html)
        if total > MAX_BYTES:
            body_html = body_html[: MAX_BYTES - len(style_html)] + "\n<!-- …truncated -->"

    page = CleanedPage(
        url=url,
        title=title,
        site_name=site_name,
        body_html=body_html,
        style_html=style_html,
        byte_size=len(body_html) + len(style_html),
    )
    log.info(
        "[fetch_cleaned_for_claude] cleaned %s → body=%dB styles=%dB in %dms",
        url, len(body_html), len(style_html), int((time.time() - t0) * 1000),
    )
    return page
