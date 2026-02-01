from __future__ import annotations

import argparse

from config import configure_langsmith_tracing, get_settings
from models import GraphState, MergedRunState, OpenRunState, PRSnapshot
from nodes import (
    build_graph,
    build_graph_merged_orchestrator,
    build_graph_open_orchestrator,
    github_get_pr,
)


def run_once(
    pr: PRSnapshot,
    notify_channel: str | None = None,
    use_agent: bool = True,
) -> GraphState:
    configure_langsmith_tracing()
    graph = build_graph().compile()
    settings = get_settings()
    state = GraphState(
        pr=pr,
        notify_channel=notify_channel or settings.slack_default_alert_channel,
        use_agent=use_agent,
    )
    result = graph.invoke(state)
    if isinstance(result, GraphState):
        return result
    return GraphState.model_validate(result)


def build_trace_data(result: GraphState) -> dict:
    return {
        "pr_id": result.pr.pr_id,
        "reasons": result.attention_reason,
        "review_quality": result.review_quality_score,
        "description_quality": result.description_score,
        "last_error": result.last_error,
    }


def run_once_with_trace(
    repo_slug: str,
    pr_number: int,
    notify_channel: str | None = None,
    use_agent: bool = True,
) -> dict:
    pr = github_get_pr(repo_slug=repo_slug, pr_number=pr_number)
    result = run_once(pr, notify_channel=notify_channel, use_agent=use_agent)
    return build_trace_data(result)


def main() -> None:
    configure_langsmith_tracing()
    _ = get_settings()
    parser = argparse.ArgumentParser(description="Run PR attentionifier")
    parser.add_argument(
        "graph",
        choices=["open", "merged", "mermaid"],
        help="Graph to run (open or merged), or print mermaid",
    )
    parser.add_argument("--repo", help="Repo slug in owner/repo format")
    parser.add_argument("--pr", type=int, help="PR number to evaluate")
    parser.add_argument(
        "--skip-agent",
        action="store_true",
        help="Skip LLM agent judgment and use rule-based scoring",
    )
    args = parser.parse_args()

    if args.graph == "mermaid":
        graph = build_graph().compile()
        print(graph.get_graph().draw_mermaid())
        return

    if args.pr is not None:
        if not args.repo:
            raise SystemExit("--repo is required when evaluating a single PR")
        pr = github_get_pr(repo_slug=args.repo, pr_number=args.pr)
        result = run_once(pr, use_agent=not args.skip_agent)
        print(build_trace_data(result))
        return

    repo_slugs = [args.repo] if args.repo else get_settings().github_repo_slugs
    if args.graph == "merged":
        graph = build_graph_merged_orchestrator().compile()
        state = MergedRunState(repo_slugs=repo_slugs, use_agent=not args.skip_agent)
        result = graph.invoke(state)
        if not isinstance(result, MergedRunState):
            result = MergedRunState.model_validate(result)
        print(
            {
                "count": len(result.results),
                "last_error": result.last_error,
            }
        )
        return

    graph = build_graph_open_orchestrator().compile()
    state = OpenRunState(repo_slugs=repo_slugs, use_agent=not args.skip_agent)
    result = graph.invoke(state)
    if not isinstance(result, OpenRunState):
        result = OpenRunState.model_validate(result)
    print(
        {
            "count": len(result.results),
            "last_error": result.last_error,
        }
    )


if __name__ == "__main__":
    main()
