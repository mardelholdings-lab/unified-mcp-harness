"""Persistent memory store — a JSON file on disk, namespaced key/value
with a tiny token-overlap search. Survives restarts (that's the point:
an OS remembers; a chat window doesn't)."""
from __future__ import annotations

import json
import time
from pathlib import Path


class MemoryStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, dict] = {}
        if self.path.exists():
            self._data = json.loads(self.path.read_text() or "{}")

    def _flush(self) -> None:
        self.path.write_text(json.dumps(self._data, indent=2, sort_keys=True))

    def put(self, namespace: str, key: str, value) -> None:
        self._data.setdefault(namespace, {})[key] = {
            "value": value, "updated_at": time.time()}
        self._flush()

    def get(self, namespace: str, key: str, default=None):
        entry = self._data.get(namespace, {}).get(key)
        return default if entry is None else entry["value"]

    def delete(self, namespace: str, key: str) -> bool:
        existed = key in self._data.get(namespace, {})
        if existed:
            del self._data[namespace][key]
            self._flush()
        return existed

    def list(self, namespace: str) -> dict:
        return {k: v["value"] for k, v in self._data.get(namespace, {}).items()}

    def search(self, query: str) -> list[tuple[str, str, object]]:
        """Token-overlap search across all namespaces. Deterministic, no embeddings."""
        terms = {t.lower() for t in query.split() if t}
        hits = []
        for ns, entries in self._data.items():
            for key, entry in entries.items():
                hay = f"{key} {entry['value']}".lower()
                score = sum(1 for t in terms if t in hay)
                if score:
                    hits.append((score, ns, key, entry["value"]))
        hits.sort(key=lambda h: -h[0])
        return [(ns, key, val) for _, ns, key, val in hits]
