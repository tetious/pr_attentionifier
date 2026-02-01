from __future__ import annotations

import argparse
import json
import sys
import time
import re
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "src"))

from config import get_settings  # noqa: E402
from pr_attentionifier import run_once_with_trace  # noqa: E402


@dataclass
class ScoreCheck:
    expected: Any
    actual: Optional[int]
    distance: Optional[int] = None
    score: Optional[float] = None


def _normalize_reason(text: str) -> str:
    lowered = text.lower().strip()
    return re.sub(r"[^a-z0-9\s]", "", lowered)


def _tokenize_clause(text: str) -> List[str]:
    normalized = _normalize_reason(text)
    return [token for token in normalized.split() if token]


def _clause_overlap_ratio(expected_clause: str, actual_reason: str) -> float:
    expected_tokens = set(_tokenize_clause(expected_clause))
    if not expected_tokens:
        return 0.0
    actual_tokens = set(_tokenize_clause(actual_reason))
    overlap = expected_tokens.intersection(actual_tokens)
    return len(overlap) / len(expected_tokens)


def _reason_matches(expected: str, actual_reasons: Iterable[str]) -> bool:
    clauses = [clause.strip() for clause in re.split(r"[.;,]", expected) if clause.strip()]
    if not clauses:
        return False
    for clause in clauses:
        for reason in actual_reasons:
            if _clause_overlap_ratio(clause, reason) >= 0.5:
                return True
    return False


def _score_in_range(expected: Any, actual: Optional[int], tolerance: int) -> ScoreCheck:
    if actual is None:
        return ScoreCheck(expected=expected, actual=actual, distance=None, score=0.0)

    if isinstance(expected, dict):
        min_val = expected.get("min")
        max_val = expected.get("max")
        if min_val is None or max_val is None:
            return ScoreCheck(expected=expected, actual=actual, distance=None, score=0.0)
        if min_val <= actual <= max_val:
            return ScoreCheck(expected=expected, actual=actual, distance=0, score=1.0)
        distance = min(abs(actual - min_val), abs(actual - max_val))
        score = max(0.0, 1.0 - (distance / 100))
        return ScoreCheck(expected=expected, actual=actual, distance=distance, score=score)

    if isinstance(expected, (list, tuple)) and len(expected) == 2:
        min_val, max_val = expected
        if min_val <= actual <= max_val:
            return ScoreCheck(expected=expected, actual=actual, distance=0, score=1.0)
        distance = min(abs(actual - min_val), abs(actual - max_val))
        score = max(0.0, 1.0 - (distance / 100))
        return ScoreCheck(expected=expected, actual=actual, distance=distance, score=score)

    if isinstance(expected, (int, float)):
        distance = abs(actual - int(expected))
        score = 1.0 if distance <= tolerance else max(0.0, 1.0 - (distance / 100))
        return ScoreCheck(expected=expected, actual=actual, distance=distance, score=score)

    return ScoreCheck(expected=expected, actual=actual, distance=None, score=0.0)


def _compute_checks(expected: Dict[str, Any], actual: Dict[str, Any], tolerance: int) -> Dict[str, Any]:
    expected_review = expected.get("review_quality")
    expected_description = expected.get("description_quality")
    reason_must = expected.get("reason_must", []) or []
    reason_must_not = expected.get("reason_must_not", []) or []

    review_check = _score_in_range(expected_review, actual.get("review_quality"), tolerance)
    description_check = _score_in_range(expected_description, actual.get("description_quality"), tolerance)

    actual_reasons = actual.get("reasons", []) or []
    missing_reasons: List[str] = []
    unexpected_reasons: List[str] = []
    for expected_reason in reason_must:
        if not _reason_matches(str(expected_reason), actual_reasons):
            missing_reasons.append(str(expected_reason))
    for forbidden in reason_must_not:
        if _reason_matches(str(forbidden), actual_reasons):
            unexpected_reasons.append(str(forbidden))

    must_total = len(reason_must)
    must_hits = must_total - len(missing_reasons)
    must_score = (must_hits / must_total) if must_total else 1.0

    must_not_total = len(reason_must_not)
    must_not_violations = len(unexpected_reasons)
    must_not_score = 1.0
    if must_not_total:
        must_not_score = max(0.0, 1.0 - (must_not_violations / must_not_total))

    reasons_score = round(must_score * must_not_score, 3)
    error_score = 1.0 if actual.get("last_error") is None else 0.0
    component_scores = [
        review_check.score or 0.0,
        description_check.score or 0.0,
        reasons_score,
        error_score,
    ]
    total_score = round(sum(component_scores) / len(component_scores), 3)

    return {
        "review_quality": review_check.__dict__,
        "description_quality": description_check.__dict__,
        "reasons_score": reasons_score,
        "reason_must_hits": must_hits,
        "reason_must_total": must_total,
        "reason_must_not_violations": must_not_violations,
        "reason_must_not_total": must_not_total,
        "missing_reasons": missing_reasons,
        "unexpected_reasons": unexpected_reasons,
        "last_error": actual.get("last_error"),
        "error_score": error_score,
        "total_score": total_score,
    }


def _resolve_repo_slug(repo_value: str, owner: Optional[str]) -> str:
    if "/" in repo_value:
        return repo_value

    settings = get_settings()
    if settings.github_repo_slugs:
        matches = [slug for slug in settings.github_repo_slugs if slug.endswith(f"/{repo_value}")]
        if len(matches) == 1:
            return matches[0]

    if owner:
        return f"{owner}/{repo_value}"

    raise SystemExit(
        f"Cannot resolve repo slug for '{repo_value}'. Provide --owner or set github_repo_slugs."
    )


def _load_golden(path: Path) -> List[Dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise SystemExit("golden.json must contain a list of cases")
    return payload


def _parse_pr_filter(pr_arg: Optional[str]) -> Optional[set[int]]:
    if not pr_arg:
        return None
    values: set[int] = set()
    for part in pr_arg.split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            raise SystemExit("--pr must be a comma-separated list of integers")
        values.add(int(part))
    return values if values else None


def _evaluate_case(
    case: Dict[str, Any],
    owner: Optional[str],
    tolerance: int,
) -> Dict[str, Any]:
    repo_value = case.get("repo")
    pr_number = case.get("pr")
    if not repo_value or pr_number is None:
        raise SystemExit("Each golden case must include 'repo' and 'pr'")

    repo_slug = _resolve_repo_slug(str(repo_value), owner)

    start = time.perf_counter()
    trace = run_once_with_trace(repo_slug=repo_slug, pr_number=int(pr_number))
    duration = time.perf_counter() - start

    expected_review = case.get("review_quality")
    expected_description = case.get("description_quality")
    expected_reasons = case.get("reasons", [])
    reason_must = case.get("reason_must", expected_reasons) or []
    reason_must_not = case.get("reason_must_not", []) or []
    expected = {
        "review_quality": expected_review,
        "description_quality": expected_description,
        "reason_must": reason_must,
        "reason_must_not": reason_must_not,
    }
    checks = _compute_checks(expected, trace, tolerance)

    return {
        "repo": repo_slug,
        "pr": int(pr_number),
        "type": case.get("type"),
        "latency_seconds": round(duration, 3),
        "expected": {
            "review_quality": expected_review,
            "description_quality": expected_description,
            "reason_must": reason_must,
            "reason_must_not": reason_must_not,
        },
        "actual": trace,
        "checks": checks,
    }


def _recompute_case(case: Dict[str, Any], tolerance: int) -> Dict[str, Any]:
    expected = case.get("expected", {})
    actual = case.get("actual", {})

    case["checks"] = _compute_checks(expected, actual, tolerance)
    return case


def _recompute_summary(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    total_score = sum(result["checks"]["total_score"] for result in results) if results else 0.0
    avg_total_score = round(total_score / len(results), 3) if results else 0.0
    avg_review_score = round(
        sum(result["checks"]["review_quality"]["score"] or 0.0 for result in results) / len(results),
        3,
    ) if results else 0.0
    avg_description_score = round(
        sum(result["checks"]["description_quality"]["score"] or 0.0 for result in results) / len(results),
        3,
    ) if results else 0.0
    avg_reasons_score = round(
        sum(result["checks"]["reasons_score"] for result in results) / len(results),
        3,
    ) if results else 0.0
    per_test_scores = [
        {
            "repo": result.get("repo"),
            "pr": result.get("pr"),
            "type": result.get("type"),
            "total_score": result["checks"]["total_score"],
            "review_score": result["checks"]["review_quality"]["score"],
            "description_score": result["checks"]["description_quality"]["score"],
            "reasons_score": result["checks"]["reasons_score"],
            "error_score": result["checks"]["error_score"],
        }
        for result in results
    ]
    return {
        "total": len(results),
        "avg_total_score": avg_total_score,
        "avg_review_score": avg_review_score,
        "avg_description_score": avg_description_score,
        "avg_reasons_score": avg_reasons_score,
        "per_test": per_test_scores,
    }


def _default_output_path() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = ROOT / "eval_results"
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"results.{stamp}.json"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run golden set eval harness")
    parser.add_argument(
        "--recompute",
        action="store_true",
        help="Recompute scores from an existing eval_results.json",
    )
    parser.add_argument(
        "--golden",
        default=str(ROOT / "golden.json"),
        help="Path to golden.json",
    )
    parser.add_argument(
        "--in",
        dest="input_path",
        help="Input eval_results.json when using --recompute",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Output path for results JSON (defaults to eval_results/eval_results_<timestamp>.json)",
    )
    parser.add_argument("--owner", help="Owner/org to prefix repo names")
    parser.add_argument(
        "--tolerance",
        type=int,
        default=5,
        help="Allowed absolute score delta for exact expected values",
    )
    parser.add_argument(
        "--pr",
        help="Comma-separated PR numbers to run (e.g., 123,456)",
    )
    args = parser.parse_args()

    output_path = Path(args.out) if args.out else _default_output_path()
    pr_filter = _parse_pr_filter(args.pr)

    if args.recompute:
        if not args.input_path:
            raise SystemExit("--recompute requires --in to point to eval_results.json")
        input_path = Path(args.input_path)
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or "results" not in payload:
            raise SystemExit("Recompute expects eval_results.json with a top-level 'results' field")
        results = payload.get("results", [])
        if pr_filter is not None:
            results = [result for result in results if int(result.get("pr", -1)) in pr_filter]
        results = [_recompute_case(result, args.tolerance) for result in results]
        summary = _recompute_summary(results)
        output = {
            "summary": summary,
            "results": results,
        }
        output_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
        print(json.dumps(summary, indent=2))
        return

    golden_path = Path(args.golden)
    cases = _load_golden(golden_path)
    if pr_filter is not None:
        cases = [case for case in cases if int(case.get("pr", -1)) in pr_filter]

    results: List[Dict[str, Any]] = []
    for case in cases:
        results.append(_evaluate_case(case, args.owner, args.tolerance))

    summary = _recompute_summary(results)

    output = {
        "summary": summary,
        "results": results,
    }
    output_path.write_text(json.dumps(output, indent=2), encoding="utf-8")

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
