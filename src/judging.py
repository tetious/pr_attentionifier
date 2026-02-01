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
- multiple human reviewers participated
- substantive feedback (review comments or detailed review bodies)
- follow-up comments after changes were requested

Signals to consider for description quality (negative):
- missing or very short body (<100 chars)
- no summary/intent
- no testing notes
- no issue/ticket link
- large diff without risk notes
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

Return JSON with: review_quality_score (0-100), description_score (0-100), review_signals (array), description_signals (array).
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
        return chain.invoke({"snapshot": pr.model_dump()})
    except Exception:  # noqa: BLE001
        return None
