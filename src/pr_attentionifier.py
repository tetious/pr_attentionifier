from __future__ import annotations

import argparse

from config import configure_langsmith_tracing, get_settings
from models import GraphState, PRSnapshot
from nodes import build_graph, github_get_pr, github_list_open_prs


def run_once(pr: PRSnapshot, notify_channel: str | None = None) -> GraphState:
    configure_langsmith_tracing()
    graph = build_graph().compile()
    settings = get_settings()
    state = GraphState(
        pr=pr,
        notify_channel=notify_channel or settings.slack_default_alert_channel,
    )
    result = graph.invoke(state)
    if isinstance(result, GraphState):
        return result
    return GraphState.model_validate(result)


def main() -> None:
    configure_langsmith_tracing()
    _ = get_settings()
    parser = argparse.ArgumentParser(description="Run PR attentionifier")
    parser.add_argument("--mermaid", action="store_true", help="Print graph mermaid")
    parser.add_argument("--repo", help="Repo slug in owner/repo format")
    parser.add_argument("--pr", type=int, help="PR number to evaluate")
    args = parser.parse_args()

    if args.mermaid:
        graph = build_graph().compile()
        print(graph.get_graph().draw_mermaid())
        return

    if args.repo or args.pr:
        if not args.repo or args.pr is None:
            raise SystemExit("Both --repo and --pr are required to evaluate a single PR")
        pr = github_get_pr(repo_slug=args.repo, pr_number=args.pr)
        result = run_once(pr)
        print(
            {
                "pr_id": result.pr.pr_id,
                "reasons": result.attention_reason,
                "review_quality": result.review_quality_score,
                "description_quality": result.description_score,
                "last_error": result.last_error,
            }
        )
        return

    repo_slugs = get_settings().github_repo_slugs
    for slug in repo_slugs:
        for pr in github_list_open_prs(repo_slug=slug):
            result = run_once(pr)
            # print(result.model_dump_json())
            print(
                {
                    "pr_id": result.pr.pr_id,
                    "reasons": result.attention_reason,
                    "review_quality": result.review_quality_score,
                    "description_quality": result.description_score,
                    "last_error": result.last_error,
                }
            )


if __name__ == "__main__":
    main()
