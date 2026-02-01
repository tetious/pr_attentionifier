from __future__ import annotations

from typing import Optional

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

from config import get_settings
from models import PRSnapshot, QualityJudgment


def judge_quality_with_agent(pr: PRSnapshot) -> Optional[QualityJudgment]:
    """
    Uses an LLM agent to judge review/description quality based on the plan's signals.
    Returns None if the model can't be called (e.g., missing API key).
    """
    try:
        def _is_bot_type(actor_type: object) -> bool:
            if not actor_type:
                return False
            return str(actor_type).lower() == "bot"

        def _is_bot_review(review: dict) -> bool:
            return _is_bot_type(review.get("type"))

        def _is_pull_request_overview(body: object) -> bool:
            if not body:
                return False
            return "pull request overview" in str(body).lower()

        def _strip_copilot_review_content(snapshot: dict) -> dict:
            review_status = snapshot.get("review_status") or {}
            reviews = review_status.get("reviews") or []
            review_comments = review_status.get("review_comments") or []

            filtered_reviews = [
                r
                for r in reviews
                if not (
                    _is_bot_review(r)
                    and _is_pull_request_overview(r.get("body"))
                )
            ]
            filtered_review_comments = [
                c
                for c in review_comments
                if not (
                    _is_bot_review(c)
                    and _is_pull_request_overview(c.get("body"))
                )
            ]

            review_status["reviews"] = filtered_reviews
            review_status["review_comments"] = filtered_review_comments
            snapshot["review_status"] = review_status
            return snapshot

        parser = PydanticOutputParser(pydantic_object=QualityJudgment)
        prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "You score PR review quality and PR description quality based on the provided signals. "
                    "Be consistent and balanced: apply penalties only when evidence is present, and reward "
                    "strong review practices. Return JSON only.",
                ),
                (
                    "user",
                    """
Signals to consider for review quality (negative):
- approval before checks pass
- approval within minutes of last push on large diffs
- large diff + single short approval + no follow-up comments

Signals to consider for review quality (positive):
- mix of CHANGES_REQUESTED and APPROVED across reviewers indicating iteration
- multiple human reviewers participated (with comments or approvals)
- substantive feedback (review comments or detailed review bodies)
- follow-up comments after changes were requested

Signals to consider for description quality (negative):
- missing or very short body (<100 chars)
- no summary/intent
- no testing notes
- no issue/ticket link
- large diff (more than 1000 lines) without risk notes
- ambiguous scope or unclear impact

Signals to consider for description quality (positive):
- clear summary of changes and intent
- testing notes with commands/results
- links to issue/ticket or related context
- risk/rollout notes for large diffs
- screenshots/logs for UI or behavior changes

PR snapshot:
{snapshot}

Review quality rubric (use content of comments):
- 90-100 (Excellent): Multiple human reviewers; substantive, actionable feedback; evidence of iteration (CHANGES_REQUESTED then APPROVED); tests/risks questioned; reviewer engages with code specifics or edge cases.
- 75-89 (Strong): At least one human reviewer provides substantive feedback or follow-up questions; approval reflects understanding of intent; some iteration or cross-checking present.
- 60-74 (Adequate): Review performed but mostly high-level or brief; limited code-specific feedback; approval given with minimal questions; little iteration.
- 40-59 (Weak): Mostly perfunctory approvals (short/emoji), minimal substance, or reviewer missed obvious issues; weak engagement with risks/tests.
- 0-39 (Poor): No meaningful human review or approvals are premature/unchecked; signals suggest rubber-stamping.

Description quality rubric (use content of description):
- 90-100 (Excellent): Clear summary/intent, scope, testing notes, and risk/rollout; links to issues; includes artifacts (screenshots/logs) when relevant.
- 75-89 (Strong): Summary and testing notes present; links to context; minor gaps in risks or artifacts.
- 60-74 (Adequate): Basic summary or intent stated; minimal testing detail or missing links; still understandable.
- 40-59 (Weak): Vague or incomplete description; missing testing and context links; unclear impact.
- 0-39 (Poor): Empty or near-empty description; no testing or context; unclear what changed.

Scoring guidance:
- Use the rubric band first, then adjust within the band based on quantity/quality of feedback.
- Avoid penalizing mixed CHANGES_REQUESTED + APPROVED; this is generally a positive signal.
- Ignore requested/assigned reviewers who did not comment or approve.
- If there are zero human approvals and the PR is not merged, do not score review quality; return review_score = 0 and add a review_signals entry like "No approvals yet; review quality not assessed".
- If the PR is merged with zero approvals, treat this as a major negative signal, score review quality at -100, and add a review_signals entry like "Merged with zero approvals; SOC2 violation.".
- If the description is empty or only whitespace, set description_score = 0 and add a description_signals entry like "Description is empty".
- If the description is an unaltered copy of an auto-generated template (e.g., "Pull Request Overview" from Copilot), set description_score = 0.

Output rules for signals:
- Use short natural-language sentences (3–12 words).
- Include "positive:" and "negative:" prefixes to indicate signal type.
- Keep each signal self-contained and human-readable.

IMPORTANT:
Return JSON with: review_score (0-100), description_score (0-100), review_signals (array), description_signals (array).
""",
                ),
            ]
        )
        settings = get_settings()
        model_kwargs = {"model": settings.openai_model, "temperature": 0}
        if settings.openai_api_key:
            model_kwargs["api_key"] = settings.openai_api_key
        model = ChatOpenAI(**model_kwargs)
        chain = prompt | model | parser
        snapshot = pr.model_dump(exclude_none=False)
        snapshot["description"] = pr.description or ""
        snapshot = _strip_copilot_review_content(snapshot)
        return chain.invoke({"snapshot": snapshot})
    except Exception:  # noqa: BLE001
        return None
