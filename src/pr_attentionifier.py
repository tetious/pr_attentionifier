from __future__ import annotations

import sys

from models import GraphState, PRSnapshot
from nodes import build_graph, github_list_open_prs


def run_once(pr: PRSnapshot) -> GraphState:
    graph = build_graph().compile()
    state = GraphState(pr=pr)
    return graph.invoke(state)


def main() -> None:
    if "--mermaid" in sys.argv:
        graph = build_graph().compile()
        print(graph.get_graph().draw_mermaid())
        return

    for pr in github_list_open_prs():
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
