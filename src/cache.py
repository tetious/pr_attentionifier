from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict


_CACHE_DIR = Path(__file__).resolve().parent.parent / "_cache"
_REPORTED_MERGED_FILE = _CACHE_DIR / "reported_merged.json"


def _cache_filename(key: str) -> str:
    safe_key = re.sub(r"[^A-Za-z0-9_.-]+", "_", key).strip("_") or "cache"
    return f"{safe_key}.json"


def read_cached_response(key: str) -> Optional[object]:
    path = _CACHE_DIR / _cache_filename(key)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def write_cached_response(key: str, payload: object) -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _CACHE_DIR / _cache_filename(key)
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
