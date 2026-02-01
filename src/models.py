from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class PRSnapshot(BaseModel):
    pr_id: int
    repo: str
    url: str
    author: str
    updated_at: str
    state: str = ""
    merged_at: Optional[str] = None
    files_touched: List[str]
    labels: List[str] = Field(default_factory=list)
    reviewers: List[str] = Field(default_factory=list)
    checks_status: Optional[Dict[str, str]] = None
    review_status: Optional[Dict[str, Any]] = None
    description: str = ""
    diff_stats: Dict[str, int] = Field(default_factory=lambda: {"files": 0, "loc": 0})
    last_push_minutes_ago: Optional[int] = None


class GraphState(BaseModel):
    pr: PRSnapshot
    ownership_match: bool = False
    significance_score: int = 0
    review_quality_score: int = 100
    description_score: int = 100
    hours_since_update: Optional[float] = None
    use_agent: bool = True
    attention_reason: List[str] = Field(default_factory=list)
    notify_channel: Optional[str] = None
    retries: int = 0
    last_error: Optional[str] = None


class OpenRunState(BaseModel):
    repo_slugs: List[str] = Field(default_factory=list)
    notify_channel: Optional[str] = None
    use_agent: bool = True
    results: List[GraphState] = Field(default_factory=list)
    last_error: Optional[str] = None


class MergedRunState(BaseModel):
    repo_slugs: List[str] = Field(default_factory=list)
    notify_channel: Optional[str] = None
    use_agent: bool = True
    since_days: int = 14
    reported_pr_ids: List[int] = Field(default_factory=list)
    results: List[GraphState] = Field(default_factory=list)
    last_error: Optional[str] = None


class QualityJudgment(BaseModel):
    review_quality_score: int = Field(ge=0, le=100)
    description_score: int = Field(ge=0, le=100)
    review_signals: List[str] = Field(default_factory=list)
    description_signals: List[str] = Field(default_factory=list)


@dataclass
class ToolResponse:
    ok: bool
    detail: str
