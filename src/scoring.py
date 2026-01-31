from __future__ import annotations

from typing import Optional

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

from config import get_settings
from models import PRSnapshot, QualityJudgment


def score_significance(pr: PRSnapshot) -> int:
    score = 0
    if any("services/" in f for f in pr.files_touched):
        score += 50
    if any(lbl in {"core", "critical"} for lbl in pr.labels):
        score += 30
    if pr.diff_stats.get("files", 0) >= 10 or pr.diff_stats.get("loc", 0) >= 500:
        score += 20
    return min(score, 100)


def score_review_quality(pr: PRSnapshot) -> int:
    score = 100
    review = pr.review_status or {}
    approvals = int(review.get("approvals", 0))
    comments = [str(c).strip() for c in review.get("comments", [])]
    short_only = all(len(c) < 20 for c in comments) and comments
    emoji_only = all(c in {"👍", "✅", "🚢"} for c in comments) and comments

    if short_only or emoji_only:
        score -= 30
    if pr.checks_status and any(v in {"fail", "missing"} for v in pr.checks_status.values()):
        score -= 20
    if pr.last_push_minutes_ago is not None and pr.last_push_minutes_ago <= 5:
        score -= 15
    if pr.diff_stats.get("files", 0) >= 8 and approvals == 1 and short_only:
        score -= 20

    tiny_pr = pr.diff_stats.get("files", 0) <= 5 and pr.diff_stats.get("loc", 0) <= 50
    return 100 if tiny_pr else max(score, 0)


def score_description(pr: PRSnapshot) -> int:
    score = 100
    body = pr.description.strip()

    if len(body) < 100:
        score -= 25
    if "summary" not in body.lower():
        score -= 15
    if "test" not in body.lower():
        score -= 25
    if "http" not in body.lower() and "jira" not in body.lower() and "issue" not in body.lower():
        score -= 10
    if pr.diff_stats.get("files", 0) >= 10 and "risk" not in body.lower():
        score -= 10

    tiny_pr = pr.diff_stats.get("files", 0) <= 5 and pr.diff_stats.get("loc", 0) <= 50
    return 100 if tiny_pr else max(score, 0)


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
                    "Be consistent and conservative. Return JSON only.",
                ),
                (
                    "user",
                    """
Signals to consider for review quality:
- very short approval body (<20 chars) or emoji-only
- approval before checks pass
- approval within minutes of last push on large diffs
- large diff + single short approval + no follow-up comments

Signals to consider for description quality:
- missing or very short body (<100 chars)
- no summary/intent
- no testing notes
- no issue/ticket link
- large diff without risk notes

PR snapshot:
{snapshot}

Return JSON with: review_quality_score (0-100), description_score (0-100), reasons (array).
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
