from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, Optional


_CACHE_DIR = Path(__file__).resolve().parent.parent / "_cache"


def _cache_key(endpoint: str, params: Optional[Dict[str, str]] = None) -> str:
    payload = {
        "endpoint": endpoint,
        "params": params or {},
    }
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def read_cached_response(endpoint: str, params: Optional[Dict[str, str]] = None) -> Optional[object]:
    key = _cache_key(endpoint, params)
    path = _CACHE_DIR / f"{key}.json"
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
    key = _cache_key(endpoint, params)
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _CACHE_DIR / f"{key}.json"
    try:
        path.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:  # noqa: BLE001
        return
