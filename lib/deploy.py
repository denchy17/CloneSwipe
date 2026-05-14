"""Deploy a rendered advertorial to Vercel as a single static index.html."""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

import requests

from .render import render_advertorial_html

log = logging.getLogger("deploy")

V_API = "https://api.vercel.com"


class DeployError(Exception):
    pass


def _safe_project_name(name: str) -> str:
    s = (name or "advertorial").lower()
    s = re.sub(r"[^a-z0-9-]+", "-", s)
    s = s.strip("-")[:50]
    return s or "advertorial"


def _vfetch(
    path: str,
    token: str,
    *,
    method: str = "GET",
    json_body: Optional[dict[str, Any]] = None,
    team_id: Optional[str] = None,
    timeout_s: float = 60.0,
) -> dict[str, Any]:
    url = V_API + path
    params = {"teamId": team_id} if team_id else None
    res = requests.request(
        method,
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        params=params,
        json=json_body,
        timeout=timeout_s,
    )
    text = res.text or ""
    try:
        data = res.json() if text else {}
    except Exception:
        data = {}
    if not res.ok:
        msg = (data.get("error") or {}).get("message") if isinstance(data, dict) else None
        raise DeployError(f"Vercel {res.status_code}: {msg or text[:300]}")
    return data


def deploy_to_vercel(
    advertorial: dict[str, Any],
    *,
    project_name: str,
    vercel_token: str,
    team_id: Optional[str] = None,
    custom_domain: Optional[str] = None,
) -> dict[str, Any]:
    """Push a single static index.html to Vercel and (optionally) attach a domain."""
    if not vercel_token:
        raise DeployError("Missing Vercel token")
    html = render_advertorial_html(advertorial)
    safe_name = _safe_project_name(project_name)

    log.info(
        "[deploy] project=%s html=%dB customDomain=%s",
        safe_name, len(html), custom_domain,
    )

    deployment = _vfetch(
        "/v13/deployments",
        vercel_token,
        method="POST",
        json_body={
            "name": safe_name,
            "target": "production",
            "files": [{"file": "index.html", "data": html}],
            "projectSettings": {
                "framework": None,
                "buildCommand": None,
                "installCommand": None,
                "outputDirectory": None,
                "devCommand": None,
            },
        },
        team_id=team_id,
    )
    result: dict[str, Any] = {
        "ok": True,
        "url": f"https://{deployment['url']}" if deployment.get("url") else None,
        "inspectorUrl": deployment.get("inspectorUrl"),
        "deploymentId": deployment.get("id"),
    }

    if custom_domain:
        try:
            dom = _vfetch(
                f"/v10/projects/{safe_name}/domains",
                vercel_token,
                method="POST",
                json_body={"name": custom_domain},
                team_id=team_id,
            )
            result["domain"] = {
                "name": custom_domain,
                "status": "verified" if dom.get("verified") else "pending-verification",
                "verification": dom.get("verification"),
            }
        except DeployError as e:
            result["domain"] = {"name": custom_domain, "status": f"error: {e}"}

    log.info("[deploy] ✓ %s", result.get("url"))
    return result
