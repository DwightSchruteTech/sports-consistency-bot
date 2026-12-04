"""Thread-safe LRU PNG render cache keyed by query + sync version."""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from threading import Lock
from typing import Any


class RenderCache:
    """In-memory bounded LRU cache storing rendered PNG bytes."""

    def __init__(self, max_items: int = 256) -> None:
        self.max_items = max_items
        self._store: OrderedDict[str, bytes] = OrderedDict()
        self._lock = Lock()

    @staticmethod
    def build_key(kind: str, payload: Any, sync_version: str | None = None) -> str:
        if hasattr(payload, "model_dump"):
            raw = payload.model_dump(mode="json")
        else:
            raw = payload
        serialized = json.dumps(
            {"kind": kind, "payload": raw, "sync_version": sync_version or "none"},
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def get(self, key: str) -> bytes | None:
        with self._lock:
            val = self._store.get(key)
            if val is not None:
                self._store.move_to_end(key)
            return val

    def set(self, key: str, data: bytes) -> None:
        with self._lock:
            self._store[key] = data
            self._store.move_to_end(key)
            while len(self._store) > self.max_items:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
