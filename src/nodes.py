from __future__ import annotations

from typing import Dict, List, Literal, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from langgraph.graph import END, StateGraph

from cache import add_reported_pr_ids, read_reported_pr_ids
from models import GraphState, MergedRunState, OpenRunState, PRSnapshot
from judging import judge_quality_with_agent
from scoring import score_description, score_review_quality, score_significance
from tools import get_pr_commits, get_pr_details, gh_api, gh_api_paginated, slack_send


# -----------------------------
# Tool implementations (GitHub)
# -----------------------------

def _build_pr_snapshot(
    repo_slug: str,
    pr_detail: dict,
    files_payload: List[dict],
    reviews_payload: List[dict],
    review_comments_payload: List[dict],
) -> PRSnapshot:
    files_touched = [f.get("filename") for f in files_payload if f.get("filename")]

    latest_reviews: Dict[str, dict] = {}
    for review in reviews_payload:
        user = review.get("user", {}).get("login")
        if user:
            latest_reviews[user] = review

    approvals = 0
    approvals_by_type = {"Bot": 0, "User": 0, "Unknown": 0}
    comments_by_type: Dict[str, List[str]] = {"Bot": [], "User": [], "Unknown": []}

    for review in latest_reviews.values():
        actor_type = review.get("user", {}).get("type") or "Unknown"
        if actor_type not in comments_by_type:
            actor_type = "Unknown"
        if review.get("state") == "APPROVED":
            approvals += 1
            approvals_by_type[actor_type] += 1
        if review.get("body"):
            comments_by_type[actor_type].append(review.get("body", ""))

    for comment in review_comments_payload:
        actor_type = comment.get("user", {}).get("type") or "Unknown"
        if actor_type not in comments_by_type:
            actor_type = "Unknown"
        if comment.get("body"):
            comments_by_type[actor_type].append(comment.get("body", ""))

    comments = [
        *comments_by_type.get("Bot", []),
        *comments_by_type.get("User", []),
        *comments_by_type.get("Unknown", []),
    ]

    tagged_reviews = [
        {
            "user": review.get("user", {}).get("login", ""),
            "type": review.get("user", {}).get("type", "Unknown"),
            "state": review.get("state", ""),
            "body": review.get("body", ""),
        }
        for review in reviews_payload
    ]
    tagged_review_comments = [
        {
            "user": comment.get("user", {}).get("login", ""),
            "type": comment.get("user", {}).get("type", "Unknown"),
            "body": comment.get("body", ""),
            "path": comment.get("path", ""),
        }
        for comment in review_comments_payload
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
        state=pr_detail.get("state", ""),
        merged_at=pr_detail.get("merged_at"),
        files_touched=files_touched,
        labels=[lbl.get("name") for lbl in pr_detail.get("labels", []) if lbl.get("name")],
        reviewers=reviewers,
        checks_status=None,
        review_status={
            "approvals": approvals,
            "approvals_by_type": approvals_by_type,
            "comments": comments,
            "comments_by_type": comments_by_type,
            "reviews": tagged_reviews,
            "review_comments": tagged_review_comments,
        },
        description=pr_detail.get("body") or "",
        diff_stats={
            "files": pr_detail.get("changed_files", 0),
            "loc": pr_detail.get("additions", 0) + pr_detail.get("deletions", 0),
        },
        last_push_minutes_ago=last_push_minutes_ago,
    )


def _hours_since_update(updated_at: str) -> Optional[float]:
    if not updated_at:
        return None
    try:
        updated_dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    now = datetime.now(timezone.utc)
    if updated_dt >= now:
        return 0.0

    total_seconds = 0.0
    cursor = updated_dt
    while cursor < now:
        next_midnight = (cursor + timedelta(days=1)).replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )
        segment_end = min(next_midnight, now)
        if cursor.weekday() < 5:
            total_seconds += (segment_end - cursor).total_seconds()
        cursor = segment_end

    return total_seconds / 3600


def github_get_pr(repo_slug: Optional[str] = None, pr_number: Optional[int] = None) -> PRSnapshot:
    if not repo_slug or not pr_number:
        raise RuntimeError("repo_slug and pr_number are required")
    payload = get_pr_details(repo_slug, pr_number)
    return _build_pr_snapshot(
        repo_slug,
        payload.get("detail", {}),
        payload.get("files", []),
        payload.get("reviews", []),
        payload.get("review_comments", []),
    )


def github_list_open_prs(repo_slug: Optional[str] = None) -> List[PRSnapshot]:
    if not repo_slug:
        raise RuntimeError("repo_slug is required")
    prs_payload = gh_api_paginated(
        f"repos/{repo_slug}/pulls",
        {"state": "open"},
    )

    snapshots: List[PRSnapshot] = []
    for pr_item in prs_payload:
        pr_number = pr_item.get("number")
        if not pr_number:
            continue

        payload = get_pr_details(repo_slug, pr_number)

        snapshots.append(
            _build_pr_snapshot(
                repo_slug,
                payload.get("detail", {}),
                payload.get("files", []),
                payload.get("reviews", []),
                payload.get("review_comments", []),
            )
        )

    return snapshots


def github_list_merged_prs(
    repo_slug: Optional[str] = None,
    since_days: int = 14,
) -> List[PRSnapshot]:
    if not repo_slug:
        raise RuntimeError("repo_slug is required")
    cutoff = datetime.now(timezone.utc) - timedelta(days=since_days)
    cutoff_str = cutoff.strftime("%Y-%m-%d")
    query = f"repo:{repo_slug} is:pr is:merged merged:>={cutoff_str}"

    items: List[dict] = []
    page = 1
    while True:
        payload = gh_api(
            "search/issues",
            {"q": query, "per_page": "100", "page": str(page)},
        )
        page_items = payload.get("items", []) if isinstance(payload, dict) else []
        if not page_items:
            break
        items.extend(page_items)
        page += 1

    snapshots: List[PRSnapshot] = []
    for pr_item in items:
        pr_number = pr_item.get("number")
        if not pr_number:
            continue

        payload = get_pr_details(repo_slug, pr_number)

        snapshots.append(
            _build_pr_snapshot(
                repo_slug,
                payload.get("detail", {}),
                payload.get("files", []),
                payload.get("reviews", []),
                payload.get("review_comments", []),
            )
        )

    return snapshots


def github_fetch_checks(pr: PRSnapshot) -> Optional[Dict[str, str]]:
    repo_slug = pr.repo
    pr_detail = gh_api(f"repos/{repo_slug}/pulls/{pr.pr_id}")
    head_sha = pr_detail.get("head", {}).get("sha")
    if not head_sha:
        return None

    check_runs = gh_api(
        f"repos/{repo_slug}/commits/{head_sha}/check-runs",
        {"per_page": "100"},
    ).get("check_runs", [])
    status_payload = gh_api(f"repos/{repo_slug}/commits/{head_sha}/status")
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
    viewer = gh_api("user").get("login")
    if not viewer:
        return False
    commits = get_pr_commits(repo_slug, pr.pr_id)
    for commit in commits:
        author = commit.get("author", {}).get("login")
        committer = commit.get("committer", {}).get("login")
        if viewer in {author, committer}:
            return True
    return False


# -----------------------------
# Graph nodes
# -----------------------------

def _safe_node(fn):
    def _wrapped(state: GraphState) -> GraphState:
        try:
            return fn(state)
        except Exception as exc:  # noqa: BLE001
            state.last_error = f"{fn.__name__}: {exc}"
            return state

    return _wrapped


def enrich_checks(state: GraphState) -> GraphState:
    pr = state.pr
    def _apply_checks() -> None:
        pr.checks_status = pr.checks_status or github_fetch_checks(pr)
    _apply_checks()
    return state


def enrich_open_metadata(state: GraphState) -> GraphState:
    pr = state.pr
    state.ownership_match = github_get_blame_ownership(pr)
    state.significance_score = score_significance(pr)
    state.hours_since_update = _hours_since_update(pr.updated_at)
    if state.hours_since_update is not None and state.hours_since_update > 24:
        state.attention_reason.append("stale_pr: {:.1f} days since last update.".format(state.hours_since_update / 24.0))
    return state


def enrich_quality(state: GraphState) -> GraphState:
    pr = state.pr
    state.review_quality_score = score_review_quality(pr)
    state.description_score = score_description(pr)
    if state.use_agent:
        agent_judgment = judge_quality_with_agent(pr)
        if agent_judgment:
            state.review_quality_score = agent_judgment.review_quality_score
            state.description_score = agent_judgment.description_score
            state.attention_reason.extend(
                [
                    f"Review: {signal}"
                    for signal in agent_judgment.review_signals
                    if signal
                ]
            )
            state.attention_reason.extend(
                [
                    f"Description: {signal}"
                    for signal in agent_judgment.description_signals
                    if signal
                ]
            )
    return state


def decide_route_open(state: GraphState) -> Literal["retry_checks", "notify_now", "add_to_digest"]:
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

    return "add_to_digest"


def decide_route_merged(state: GraphState) -> Literal["retry_checks", "notify_now", "add_to_digest"]:
    pr = state.pr

    if pr.checks_status is None and state.retries < 2:
        return "retry_checks"

    if state.review_quality_score < 60:
        state.attention_reason.append("rubber_stamp_review")
        return "notify_now"

    if pr.checks_status and any(
        "codeql" in name.lower() and status == "fail"
        for name, status in pr.checks_status.items()
    ):
        state.attention_reason.append("codeql_failed")
        return "notify_now"

    return "add_to_digest"


def retry_checks(state: GraphState) -> GraphState:
    state.retries += 1
    state.pr.checks_status = github_fetch_checks(state.pr)
    return state


def decide_state(state: GraphState) -> Literal["open", "merged"]:
    pr = state.pr
    if pr.state == "closed" and pr.merged_at:
        return "merged"
    return "open"


def route_by_state(state: GraphState) -> GraphState:
    return state


def notify_now(state: GraphState) -> GraphState:
    message = f"PR {state.pr.pr_id} needs attention: {', '.join(state.attention_reason)}"
    response = slack_send(message)
    state.last_error = None if response.ok else response.detail
    return state


def add_to_digest(state: GraphState) -> GraphState:
    message = f"PR {state.pr.pr_id} added to digest"
    response = slack_send(message)
    state.last_error = None if response.ok else response.detail
    return state


def verify(state: GraphState) -> GraphState:
    if state.last_error:
        state.attention_reason.append("notify_failed")
    return state


def build_graph() -> StateGraph:
    graph = StateGraph(GraphState)
    graph.add_node("route_by_state", _safe_node(route_by_state))
    graph.add_node("enrich_checks_open", _safe_node(enrich_checks))
    graph.add_node("enrich_checks_merged", _safe_node(enrich_checks))
    graph.add_node("enrich_open_metadata", _safe_node(enrich_open_metadata))
    graph.add_node("enrich_quality_open", _safe_node(enrich_quality))
    graph.add_node("enrich_quality_merged", _safe_node(enrich_quality))
    graph.add_node("retry_checks", _safe_node(retry_checks))
    graph.add_node("notify_now", _safe_node(notify_now))
    graph.add_node("add_to_digest", _safe_node(add_to_digest))
    graph.add_node("verify", _safe_node(verify))

    graph.set_entry_point("route_by_state")
    graph.add_conditional_edges(
        "route_by_state",
        decide_state,
        {
            "open": "enrich_checks_open",
            "merged": "enrich_checks_merged",
        },
    )
    graph.add_edge("enrich_checks_open", "enrich_open_metadata")
    graph.add_edge("enrich_open_metadata", "enrich_quality_open")
    graph.add_edge("enrich_checks_merged", "enrich_quality_merged")
    graph.add_conditional_edges("enrich_quality_open", decide_route_open)
    graph.add_conditional_edges("enrich_quality_merged", decide_route_merged)
    graph.add_edge("retry_checks", "route_by_state")
    graph.add_edge("notify_now", "verify")
    graph.add_edge("add_to_digest", "verify")
    graph.add_edge("verify", END)

    return graph


def _run_pr_graph(
    pr: PRSnapshot,
    notify_channel: Optional[str],
    use_agent: bool,
) -> GraphState:
    graph = build_graph().compile()
    state = GraphState(
        pr=pr,
        notify_channel=notify_channel,
        use_agent=use_agent,
    )
    result = graph.invoke(state)
    if isinstance(result, GraphState):
        return result
    return GraphState.model_validate(result)


def _build_batch_message(title: str, results: List[GraphState]) -> str:
    lines = [f"{title} ({len(results)} PRs)"]
    for result in results:
        reasons = ", ".join(result.attention_reason) or "no_action"
        lines.append(f"- {result.pr.repo}#{result.pr.pr_id}: {reasons}")
    return "\n".join(lines)


def orchestrate_open(state: OpenRunState) -> OpenRunState:
    try:
        prs: List[PRSnapshot] = []
        for repo_slug in state.repo_slugs:
            prs.extend(github_list_open_prs(repo_slug=repo_slug))

        results: List[GraphState] = []
        if prs:
            max_workers = min(8, len(prs))
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [
                    executor.submit(
                        _run_pr_graph,
                        pr,
                        state.notify_channel,
                        state.use_agent,
                    )
                    for pr in prs
                ]
                for future in as_completed(futures):
                    results.append(future.result())

        state.results = results
        return state
    except Exception as exc:  # noqa: BLE001
        state.last_error = str(exc)
        return state


def send_open_batch(state: OpenRunState) -> OpenRunState:
    if not state.results:
        return state
    message = _build_batch_message("Open PR attention", state.results)
    response = slack_send(message)
    state.last_error = None if response.ok else response.detail
    return state


def orchestrate_merged(state: MergedRunState) -> MergedRunState:
    try:
        prs: List[PRSnapshot] = []
        for repo_slug in state.repo_slugs:
            reported = set(state.reported_pr_ids)
            reported.update(read_reported_pr_ids(repo_slug))
            merged_prs = github_list_merged_prs(
                repo_slug=repo_slug,
                since_days=state.since_days,
            )
            prs.extend([pr for pr in merged_prs if pr.pr_id not in reported])

        results: List[GraphState] = []
        if prs:
            max_workers = min(8, len(prs))
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [
                    executor.submit(
                        _run_pr_graph,
                        pr,
                        state.notify_channel,
                        state.use_agent,
                    )
                    for pr in prs
                ]
                for future in as_completed(futures):
                    results.append(future.result())

        state.results = results
        return state
    except Exception as exc:  # noqa: BLE001
        state.last_error = str(exc)
        return state


def send_merged_batch(state: MergedRunState) -> MergedRunState:
    if not state.results:
        return state
    message = _build_batch_message("Merged PR audit", state.results)
    response = slack_send(message)
    state.last_error = None if response.ok else response.detail
    return state


def record_reported_merged(state: MergedRunState) -> MergedRunState:
    if not state.results:
        return state
    repo_map: Dict[str, List[int]] = {}
    for result in state.results:
        repo_map.setdefault(result.pr.repo, []).append(result.pr.pr_id)
    for repo_slug, pr_ids in repo_map.items():
        add_reported_pr_ids(repo_slug, pr_ids)
    return state


def build_graph_open_orchestrator() -> StateGraph:
    graph = StateGraph(OpenRunState)
    graph.add_node("orchestrate_open", orchestrate_open)
    graph.add_node("send_open_batch", send_open_batch)
    graph.set_entry_point("orchestrate_open")
    graph.add_edge("orchestrate_open", "send_open_batch")
    graph.add_edge("send_open_batch", END)
    return graph


def build_graph_merged_orchestrator() -> StateGraph:
    graph = StateGraph(MergedRunState)
    graph.add_node("orchestrate_merged", orchestrate_merged)
    graph.add_node("send_merged_batch", send_merged_batch)
    graph.add_node("record_reported_merged", record_reported_merged)
    graph.set_entry_point("orchestrate_merged")
    graph.add_edge("orchestrate_merged", "send_merged_batch")
    graph.add_edge("send_merged_batch", "record_reported_merged")
    graph.add_edge("record_reported_merged", END)
    return graph
