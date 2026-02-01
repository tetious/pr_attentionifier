from __future__ import annotations

import argparse
import json
import sys
import time
import re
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
    passed: bool
    distance: Optional[int] = None


def _normalize_reason(text: str) -> str:
    lowered = text.lower().strip()
    return re.sub(r"[^a-z0-9\s]", "", lowered)


def _reason_matches(expected: str, actual_reasons: Iterable[str]) -> bool:
    expected_norm = _normalize_reason(expected)
    for reason in actual_reasons:
        reason_norm = _normalize_reason(reason)
        if expected_norm in reason_norm or reason_norm in expected_norm:
            return True
    return False


def _score_in_range(expected: Any, actual: Optional[int], tolerance: int) -> ScoreCheck:
    if actual is None:
        return ScoreCheck(expected=expected, actual=actual, passed=False, distance=None)

    if isinstance(expected, dict):
        min_val = expected.get("min")
        max_val = expected.get("max")
        if min_val is None or max_val is None:
            return ScoreCheck(expected=expected, actual=actual, passed=False, distance=None)
        if min_val <= actual <= max_val:
            return ScoreCheck(expected=expected, actual=actual, passed=True, distance=0)
        distance = min(abs(actual - min_val), abs(actual - max_val))
        return ScoreCheck(expected=expected, actual=actual, passed=False, distance=distance)

    if isinstance(expected, (list, tuple)) and len(expected) == 2:
        min_val, max_val = expected
        if min_val <= actual <= max_val:
            return ScoreCheck(expected=expected, actual=actual, passed=True, distance=0)
        distance = min(abs(actual - min_val), abs(actual - max_val))
        return ScoreCheck(expected=expected, actual=actual, passed=False, distance=distance)

    if isinstance(expected, (int, float)):
        distance = abs(actual - int(expected))
        return ScoreCheck(
            expected=expected,
            actual=actual,
            passed=distance <= tolerance,
            distance=distance,
        )

    return ScoreCheck(expected=expected, actual=actual, passed=False, distance=None)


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

    review_check = _score_in_range(expected_review, trace.get("review_quality"), tolerance)
    description_check = _score_in_range(expected_description, trace.get("description_quality"), tolerance)

    actual_reasons = trace.get("reasons", []) or []
    reasons_pass = True
    missing_reasons: List[str] = []
    unexpected_reasons: List[str] = []
    for expected in reason_must:
        if not _reason_matches(str(expected), actual_reasons):
            reasons_pass = False
            missing_reasons.append(str(expected))
    for forbidden in reason_must_not:
        if _reason_matches(str(forbidden), actual_reasons):
            reasons_pass = False
            unexpected_reasons.append(str(forbidden))

    case_pass = all([
        review_check.passed,
        description_check.passed,
        reasons_pass,
        trace.get("last_error") is None,
    ])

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
        "checks": {
            "review_quality": review_check.__dict__,
            "description_quality": description_check.__dict__,
            "reasons_pass": reasons_pass,
            "missing_reasons": missing_reasons,
            "unexpected_reasons": unexpected_reasons,
            "last_error": trace.get("last_error"),
        },
        "passed": case_pass,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run golden set eval harness")
    parser.add_argument(
        "--golden",
        default=str(ROOT / "golden.json"),
        help="Path to golden.json",
    )
    parser.add_argument(
        "--out",
        default=str(ROOT / "eval_results.json"),
        help="Output path for results JSON",
    )
    parser.add_argument("--owner", help="Owner/org to prefix repo names")
    parser.add_argument(
        "--tolerance",
        type=int,
        default=5,
        help="Allowed absolute score delta for exact expected values",
    )
    args = parser.parse_args()

    golden_path = Path(args.golden)
    cases = _load_golden(golden_path)

    results: List[Dict[str, Any]] = []
    for case in cases:
        results.append(_evaluate_case(case, args.owner, args.tolerance))

    passed = sum(1 for result in results if result["passed"])
    summary = {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
    }

    output = {
        "summary": summary,
        "results": results,
    }
    Path(args.out).write_text(json.dumps(output, indent=2), encoding="utf-8")

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
