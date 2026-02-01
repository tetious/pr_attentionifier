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
) -> object:
    command = ["gh", "api", "-X", "GET", endpoint]
    if params:
        for key, value in params.items():
            command.extend(["-f", f"{key}={value}"])
    output = _run_command(command)
    payload = json.loads(output) if output else {}
    return payload


def gh_api_paginated(
    endpoint: str,
    params: Optional[Dict[str, str]] = None,
) -> List[dict]:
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


def get_pr_details(repo_slug: str, pr_number: int) -> Dict[str, object]:
    cache_key = f"pr_details::{repo_slug}#{pr_number}"
    cached = read_cached_response(cache_key)
    if cached is not None:
        return cached

    pr_detail = gh_api(f"repos/{repo_slug}/pulls/{pr_number}")
    files_payload = gh_api_paginated(
        f"repos/{repo_slug}/pulls/{pr_number}/files",
    )
    reviews_payload = gh_api_paginated(
        f"repos/{repo_slug}/pulls/{pr_number}/reviews",
    )
    review_comments_payload = gh_api_paginated(
        f"repos/{repo_slug}/pulls/{pr_number}/comments",
    )

    combined = {
        "detail": pr_detail,
        "files": files_payload,
        "reviews": reviews_payload,
        "review_comments": review_comments_payload,
    }
    write_cached_response(cache_key, combined)
    return combined


def get_pr_commits(repo_slug: str, pr_number: int) -> List[dict]:
    cache_key = f"pr_commits::{repo_slug}#{pr_number}"
    cached = read_cached_response(cache_key)
    if cached is not None:
        return cached if isinstance(cached, list) else []

    commits = gh_api_paginated(
        f"repos/{repo_slug}/pulls/{pr_number}/commits",
    )
    write_cached_response(cache_key, commits)
    return commits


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
