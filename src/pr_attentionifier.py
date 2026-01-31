from __future__ import annotations

import sys

from config import get_settings
from models import GraphState, PRSnapshot
from nodes import build_graph, github_list_open_prs


def run_once(pr: PRSnapshot, notify_channel: str | None = None) -> GraphState:
    graph = build_graph().compile()
    settings = get_settings()
    state = GraphState(
        pr=pr,
        notify_channel=notify_channel or settings.slack_default_alert_channel,
    )
    return graph.invoke(state)


def main() -> None:
    _ = get_settings()
    if "--mermaid" in sys.argv:
        graph = build_graph().compile()
        print(graph.get_graph().draw_mermaid())
        return

    repo_slug = _get_repo_slug_from_args()
    repo_slugs = get_settings().github_repo_slugs
    for slug in repo_slugs:
        for pr in github_list_open_prs(repo_slug=slug):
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


if __name__ == "__main__":
    main()
