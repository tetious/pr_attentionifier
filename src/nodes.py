from __future__ import annotations

from typing import Dict, List, Literal

from langgraph.graph import END, StateGraph

from models import GraphState, PRSnapshot, ToolResponse
from scoring import (
    judge_quality_with_agent,
    score_description,
    score_review_quality,
    score_significance,
)


# -----------------------------
# Tool stubs (replace with real APIs)
# -----------------------------

def github_list_open_prs() -> List[PRSnapshot]:
    return [
        PRSnapshot(
            pr_id=101,
            repo="core-api",
            url="https://github.com/org/core-api/pull/101",
            author="alice",
            updated_at="2026-01-29T10:20:00Z",
            files_touched=["services/auth.py", "services/billing.py"],
            labels=["core"],
            reviewers=["bob"],
            checks_status=None,
            review_status={"approvals": 1, "comments": ["LGTM"]},
            description="Summary: Add billing hook\nTests: not run",
            diff_stats={"files": 8, "loc": 420},
            last_push_minutes_ago=5,
        )
    ]


def github_fetch_checks(pr: PRSnapshot) -> Dict[str, str]:
    return {"tests": "fail", "lint": "pass", "codeql": "missing"}


def github_get_blame_ownership(pr: PRSnapshot) -> bool:
    return any("auth" in f for f in pr.files_touched)


def slack_send(message: str, channel: str) -> ToolResponse:
    return ToolResponse(ok=True, detail=f"sent to {channel}")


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
