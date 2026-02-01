from __future__ import annotations

from models import PRSnapshot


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


