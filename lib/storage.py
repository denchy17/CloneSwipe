"""File-based JSON storage for cloned advertorials."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

DATA_DIR = Path(os.environ.get("SWIPECLONE_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data" / "sites")))


def _ensure_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def make_slug(value: str) -> str:
    s = (value or "ad").lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-")[:60]
    return s or "ad"


def list_advertorials() -> list[dict[str, Any]]:
    _ensure_dir()
    out: list[dict[str, Any]] = []
    for p in sorted(DATA_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append({
            "slug": p.stem,
            "headline": data.get("headline", ""),
            "siteName": (data.get("meta") or {}).get("siteName", ""),
            "sourceUrl": (data.get("meta") or {}).get("sourceUrl", ""),
            "savedAt": (data.get("meta") or {}).get("savedAt", ""),
            "productName": (data.get("product") or {}).get("name", ""),
        })
    return out


def load_advertorial(slug: str) -> Optional[dict[str, Any]]:
    _ensure_dir()
    p = DATA_DIR / f"{slug}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _unique_slug(base: str) -> str:
    _ensure_dir()
    taken = {p.stem for p in DATA_DIR.glob("*.json")}
    if base not in taken:
        return base
    i = 2
    while f"{base}-{i}" in taken:
        i += 1
    return f"{base}-{i}"


def save_advertorial(advertorial: dict[str, Any], slug: Optional[str] = None) -> str:
    _ensure_dir()
    base = make_slug(
        slug
        or (advertorial.get("product") or {}).get("name")
        or advertorial.get("headline")
        or "ad"
    )
    final = _unique_slug(base)

    # Stamp savedAt for visibility in listings
    meta = advertorial.setdefault("meta", {})
    meta["savedAt"] = datetime.now(timezone.utc).isoformat()

    (DATA_DIR / f"{final}.json").write_text(
        json.dumps(advertorial, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return final


def delete_advertorial(slug: str) -> bool:
    p = DATA_DIR / f"{slug}.json"
    if not p.exists():
        return False
    p.unlink()
    return True
