from __future__ import annotations

from typing import Dict, List, Literal, Optional

import json
import subprocess
from datetime import datetime, timezone
from urllib import error as urllib_error
from urllib import request as urllib_request

from langgraph.graph import END, StateGraph

from cache import read_cached_response, write_cached_response
from config import get_settings
from models import GraphState, PRSnapshot, ToolResponse
from scoring import (
    judge_quality_with_agent,
    score_description,
    score_review_quality,
    score_significance,
)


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


def _gh_api(endpoint: str, params: Optional[Dict[str, str]] = None) -> object:
    cached = read_cached_response(endpoint, params)
    if cached is not None:
        return cached
    command = ["gh", "api", "-X", "GET", endpoint]
    if params:
        for key, value in params.items():
            command.extend(["-f", f"{key}={value}"])
    output = _run_command(command)
    payload = json.loads(output) if output else {}
    write_cached_response(endpoint, params, payload)
    return payload


def _gh_api_paginated(endpoint: str, params: Optional[Dict[str, str]] = None) -> List[dict]:
    page = 1
    items: List[dict] = []
    while True:
        page_params = dict(params or {})
        page_params["per_page"] = page_params.get("per_page", 100)
        page_params["page"] = page
        payload = _gh_api(endpoint, page_params)
        if not isinstance(payload, list) or not payload:
            break
        items.extend(payload)
        page += 1
    return items


# -----------------------------
# Tool implementations (GitHub/Slack)
# -----------------------------

def _build_pr_snapshot(
    repo_slug: str,
    pr_detail: dict,
    files_payload: List[dict],
    reviews_payload: List[dict],
) -> PRSnapshot:
    files_touched = [f.get("filename") for f in files_payload if f.get("filename")]

    latest_reviews: Dict[str, dict] = {}
    for review in reviews_payload:
        user = review.get("user", {}).get("login")
        if user:
            latest_reviews[user] = review

    approvals = sum(
        1 for review in latest_reviews.values() if review.get("state") == "APPROVED"
    )
    comments = [
        review.get("body", "")
        for review in latest_reviews.values()
        if review.get("body")
    ]

    reviewers = sorted({
        *[r.get("login") for r in pr_detail.get("requested_reviewers", []) if r.get("login")],
        *[r for r in latest_reviews.keys() if r],
    })

    pushed_at = pr_detail.get("pushed_at") or pr_detail.get("updated_at")
    last_push_minutes_ago = None
    if pushed_at:
        pushed_dt = datetime.fromisoformat(pushed_at.replace("Z", "+00:00"))
        last_push_minutes_ago = int(
            (datetime.now(timezone.utc) - pushed_dt).total_seconds() / 60
        )

    return PRSnapshot(
        pr_id=pr_detail.get("number", 0),
        repo=repo_slug,
        url=pr_detail.get("html_url", ""),
        author=pr_detail.get("user", {}).get("login", ""),
        updated_at=pr_detail.get("updated_at", ""),
        files_touched=files_touched,
        labels=[lbl.get("name") for lbl in pr_detail.get("labels", []) if lbl.get("name")],
        reviewers=reviewers,
        checks_status=None,
        review_status={"approvals": approvals, "comments": comments},
        description=pr_detail.get("body") or "",
        diff_stats={
            "files": pr_detail.get("changed_files", 0),
            "loc": pr_detail.get("additions", 0) + pr_detail.get("deletions", 0),
        },
        last_push_minutes_ago=last_push_minutes_ago,
    )


def github_get_pr(repo_slug: Optional[str] = None, pr_number: Optional[int] = None) -> PRSnapshot:
    if not repo_slug or not pr_number:
        raise RuntimeError("repo_slug and pr_number are required")
    pr_detail = _gh_api(f"repos/{repo_slug}/pulls/{pr_number}")
    files_payload = _gh_api_paginated(
        f"repos/{repo_slug}/pulls/{pr_number}/files",
    )
    reviews_payload = _gh_api_paginated(
        f"repos/{repo_slug}/pulls/{pr_number}/reviews",
    )
    return _build_pr_snapshot(repo_slug, pr_detail, files_payload, reviews_payload)


def github_list_open_prs(repo_slug: Optional[str] = None) -> List[PRSnapshot]:
    if not repo_slug:
        raise RuntimeError("repo_slug is required")
    prs_payload = _gh_api_paginated(
        f"repos/{repo_slug}/pulls",
        {"state": "open"},
    )

    snapshots: List[PRSnapshot] = []
    for pr_item in prs_payload:
        pr_number = pr_item.get("number")
        if not pr_number:
            continue

        pr_detail = _gh_api(f"repos/{repo_slug}/pulls/{pr_number}")
        files_payload = _gh_api_paginated(
            f"repos/{repo_slug}/pulls/{pr_number}/files",
        )
        reviews_payload = _gh_api_paginated(
            f"repos/{repo_slug}/pulls/{pr_number}/reviews",
        )

        snapshots.append(
            _build_pr_snapshot(repo_slug, pr_detail, files_payload, reviews_payload)
        )

    return snapshots


def github_fetch_checks(pr: PRSnapshot) -> Optional[Dict[str, str]]:
    repo_slug = pr.repo
    pr_detail = _gh_api(f"repos/{repo_slug}/pulls/{pr.pr_id}")
    head_sha = pr_detail.get("head", {}).get("sha")
    if not head_sha:
        return None

    check_runs = _gh_api(
        f"repos/{repo_slug}/commits/{head_sha}/check-runs",
        {"per_page": "100"},
    ).get("check_runs", [])
    status_payload = _gh_api(f"repos/{repo_slug}/commits/{head_sha}/status")
    statuses = status_payload.get("statuses", [])

    checks: Dict[str, str] = {}
    for check in check_runs:
        name = check.get("name")
        conclusion = check.get("conclusion") or check.get("status")
        if not name:
            continue
        if conclusion == "success":
            checks[name] = "pass"
        elif conclusion in {"failure", "cancelled", "timed_out", "action_required"}:
            checks[name] = "fail"
        else:
            checks[name] = "pending"

    for status in statuses:
        context = status.get("context")
        state = status.get("state")
        if not context:
            continue
        if state == "success":
            checks[context] = "pass"
        elif state == "failure":
            checks[context] = "fail"
        else:
            checks[context] = "pending"

    return checks or None


def github_get_blame_ownership(pr: PRSnapshot) -> bool:
    repo_slug = pr.repo
    viewer = _gh_api("user").get("login")
    if not viewer:
        return False
    commits = _gh_api_paginated(
        f"repos/{repo_slug}/pulls/{pr.pr_id}/commits",
    )
    for commit in commits:
        author = commit.get("author", {}).get("login")
        committer = commit.get("committer", {}).get("login")
        if viewer in {author, committer}:
            return True
    return False


def slack_send(message: str, channel: str) -> ToolResponse:
    settings = get_settings()
    if not settings.slack_webhook_url:
        return ToolResponse(ok=True, detail=f"mocked send to {channel}")

    payload = json.dumps({"text": message, "channel": channel}).encode("utf-8")
    request = urllib_request.Request(
        settings.slack_webhook_url,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib_request.urlopen(request, timeout=10) as response:
            if 200 <= response.status < 300:
                return ToolResponse(ok=True, detail=f"sent to {channel}")
            return ToolResponse(ok=False, detail=f"Slack error: {response.status}")
    except urllib_error.URLError as exc:
        return ToolResponse(ok=False, detail=str(exc))


# -----------------------------
# Graph nodes
# -----------------------------

def enrich_pr(state: GraphState) -> GraphState:
    pr = state.pr
    try:
        pr.checks_status = pr.checks_status or github_fetch_checks(pr)
        state.ownership_match = github_get_blame_ownership(pr)
        state.significance_score = score_significance(pr)
        agent_judgment = judge_quality_with_agent(pr)
        if agent_judgment:
            state.review_quality_score = agent_judgment.review_quality_score
            state.description_score = agent_judgment.description_score
            state.attention_reason.extend(agent_judgment.reasons)
        else:
            state.review_quality_score = score_review_quality(pr)
            state.description_score = score_description(pr)
        return state
    except Exception as exc:  # noqa: BLE001
        state.last_error = str(exc)
        return state


def decide_route(state: GraphState) -> Literal["retry_checks", "notify_now", "add_to_digest"]:
    pr = state.pr

    if pr.checks_status is None and state.retries < 2:
        return "retry_checks"

    if state.review_quality_score < 60:
        state.attention_reason.append("rubber_stamp_review")
        return "notify_now"

    if state.description_score < 70:
        state.attention_reason.append("low_quality_description")
        return "notify_now"

    if state.significance_score >= 80 and pr.checks_status and any(
        v == "fail" for v in pr.checks_status.values()
    ):
        state.attention_reason.append("critical_checks_failing")
        return "notify_now"

    if state.stale_days >= 7:
        state.attention_reason.append("stale_pr")
        return "notify_now"

    return "add_to_digest"


def retry_checks(state: GraphState) -> GraphState:
    state.retries += 1
    state.pr.checks_status = github_fetch_checks(state.pr)
    return state


def notify_now(state: GraphState) -> GraphState:
    channel = state.notify_channel or "#eng-alerts"
    message = f"PR {state.pr.pr_id} needs attention: {', '.join(state.attention_reason)}"
    response = slack_send(message, channel)
    state.last_error = None if response.ok else response.detail
    return state


def add_to_digest(state: GraphState) -> GraphState:
    channel = state.notify_channel or "#eng-digest"
    message = f"PR {state.pr.pr_id} added to digest"
    response = slack_send(message, channel)
    state.last_error = None if response.ok else response.detail
    return state


def verify(state: GraphState) -> GraphState:
    if state.last_error:
        state.attention_reason.append("notify_failed")
    return state


def build_graph() -> StateGraph:
    graph = StateGraph(GraphState)
    graph.add_node("enrich_pr", enrich_pr)
    graph.add_node("retry_checks", retry_checks)
    graph.add_node("notify_now", notify_now)
    graph.add_node("add_to_digest", add_to_digest)
    graph.add_node("verify", verify)

    graph.set_entry_point("enrich_pr")
    graph.add_conditional_edges("enrich_pr", decide_route)
    graph.add_edge("retry_checks", "enrich_pr")
    graph.add_edge("notify_now", "verify")
    graph.add_edge("add_to_digest", "verify")
    graph.add_edge("verify", END)

    return graph
