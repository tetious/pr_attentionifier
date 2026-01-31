from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, Optional


_CACHE_DIR = Path(__file__).resolve().parent.parent / "_cache"
_REPORTED_MERGED_FILE = _CACHE_DIR / "reported_merged.json"


def _cache_key(endpoint: str, params: Optional[Dict[str, str]] = None) -> str:
    payload = {
        "endpoint": endpoint,
        "params": params or {},
    }
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _cache_filename(endpoint: str, params: Optional[Dict[str, str]] = None) -> str:
    key = _cache_key(endpoint, params)
    match = re.search(r"^repos/(?P<repo>[^/]+/[^/]+)/pulls/(?P<pr>\d+)", endpoint)
    if match:
        repo_slug = match.group("repo").replace("/", "_")
        pr_number = match.group("pr")
        return f"{repo_slug}_pr{pr_number}__{key}.json"
    return f"{key}.json"


def read_cached_response(endpoint: str, params: Optional[Dict[str, str]] = None) -> Optional[object]:
    path = _CACHE_DIR / _cache_filename(endpoint, params)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def write_cached_response(
    endpoint: str,
    params: Optional[Dict[str, str]],
    payload: object,
) -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _CACHE_DIR / _cache_filename(endpoint, params)
    try:
        path.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:  # noqa: BLE001
        return


def _load_reported_payload() -> Dict[str, List[int]]:
    if not _REPORTED_MERGED_FILE.exists():
        return {}
    try:
        payload = json.loads(_REPORTED_MERGED_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    if isinstance(payload, dict):
        return {
            str(key): [int(value) for value in values if str(value).isdigit()]
            for key, values in payload.items()
            if isinstance(values, list)
        }
    return {}


def read_reported_pr_ids(repo_slug: str) -> set[int]:
    payload = _load_reported_payload()
    values = payload.get(repo_slug, [])
    return {int(value) for value in values}


def add_reported_pr_ids(repo_slug: str, pr_ids: List[int]) -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    payload = _load_reported_payload()
    existing = {int(value) for value in payload.get(repo_slug, [])}
    existing.update(int(value) for value in pr_ids)
    payload[repo_slug] = sorted(existing)
    try:
        _REPORTED_MERGED_FILE.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:  # noqa: BLE001
        return
