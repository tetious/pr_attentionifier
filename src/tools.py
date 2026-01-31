from __future__ import annotations

from typing import Dict, List, Optional

import json
import subprocess
from urllib import error as urllib_error
from urllib import request as urllib_request

from cache import read_cached_response, write_cached_response
from config import get_settings
from models import ToolResponse


# -----------------------------
# Tool helpers (GitHub CLI)
# -----------------------------

def _run_command(command: List[str]) -> str:
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "Command failed")
    return result.stdout.strip()


def gh_api(
    endpoint: str,
    params: Optional[Dict[str, str]] = None,
    use_cache: bool = True,
) -> object:
    if use_cache:
        cached = read_cached_response(endpoint, params)
        if cached is not None:
            return cached
    command = ["gh", "api", "-X", "GET", endpoint]
    if params:
        for key, value in params.items():
            command.extend(["-f", f"{key}={value}"])
    output = _run_command(command)
    payload = json.loads(output) if output else {}
    if use_cache:
        write_cached_response(endpoint, params, payload)
    return payload


def gh_api_paginated(endpoint: str, params: Optional[Dict[str, str]] = None) -> List[dict]:
    page = 1
    items: List[dict] = []
    while True:
        page_params = dict(params or {})
        page_params["per_page"] = page_params.get("per_page", 100)
        page_params["page"] = page
        payload = gh_api(endpoint, page_params)
        if not isinstance(payload, list) or not payload:
            break
        items.extend(payload)
        page += 1
    return items


# -----------------------------
# Tool helpers (Slack)
# -----------------------------

def slack_send(message: str, channel: Optional[str] = None) -> ToolResponse:
    settings = get_settings()
    target = channel or settings.slack_default_alert_channel
    if not settings.slack_webhook_url:
        return ToolResponse(ok=True, detail=f"mocked send to {target}")

    payload = json.dumps({"text": message, "channel": target}).encode("utf-8")
    request = urllib_request.Request(
        settings.slack_webhook_url,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib_request.urlopen(request, timeout=10) as response:
            if 200 <= response.status < 300:
                return ToolResponse(ok=True, detail=f"sent to {target}")
            return ToolResponse(ok=False, detail=f"Slack error: {response.status}")
    except urllib_error.URLError as exc:
        return ToolResponse(ok=False, detail=str(exc))
