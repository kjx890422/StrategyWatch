"""Persistent seen-set so the same filing, headline, or txid is not alerted twice."""

from __future__ import annotations

import json
import threading
from pathlib import Path


class State:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.data: dict = {
            "bootstrapped": {},
            "filings": [],
            "press": [],
            "news_urls": [],
            "news_titles": [],
            "txids": [],
            "x_posts": [],
        }
        self._sets: dict[str, set[str]] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(loaded, dict):
            self.data.update(loaded)
        for bucket in ("filings", "press", "news_urls", "news_titles", "txids", "x_posts"):
            values = self.data.get(bucket) or []
            self.data[bucket] = list(values)
            self._sets[bucket] = set(values)
        if not isinstance(self.data.get("bootstrapped"), dict):
            self.data["bootstrapped"] = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        text = json.dumps(self.data, ensure_ascii=False, indent=2)
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.path)

    def bootstrapped(self, key: str) -> bool:
        return bool(self.data.get("bootstrapped", {}).get(key))

    def mark_bootstrapped(self, key: str) -> None:
        with self._lock:
            self.data.setdefault("bootstrapped", {})[key] = True
            self.save()

    def _set(self, bucket: str) -> set[str]:
        if bucket not in self._sets:
            self._sets[bucket] = set(self.data.get(bucket) or [])
        return self._sets[bucket]

    def has(self, bucket: str, value: str) -> bool:
        return value in self._set(bucket)

    def add(self, bucket: str, value: str, cap: int = 5000) -> None:
        if not value:
            return
        with self._lock:
            seen = self._set(bucket)
            if value in seen:
                return
            rows = self.data.setdefault(bucket, [])
            rows.append(value)
            seen.add(value)
            if len(rows) > cap:
                drop = len(rows) - cap
                for old in rows[:drop]:
                    seen.discard(old)
                del rows[:drop]
            self.save()

    def add_many(self, bucket: str, values: list[str], cap: int = 5000) -> None:
        with self._lock:
            rows = self.data.setdefault(bucket, [])
            seen = self._set(bucket)
            existing = set(rows)
            for value in values:
                if value and value not in existing:
                    rows.append(value)
                    existing.add(value)
                    seen.add(value)
            if len(rows) > cap:
                drop = len(rows) - cap
                for old in rows[:drop]:
                    seen.discard(old)
                del rows[:drop]
            self.save()

    def titles_conflict(self, title_key: str) -> bool:
        if not title_key:
            return False
        if self.has("news_titles", title_key):
            return True
        recent = self.data.get("news_titles") or []
        for old in recent[-200:]:
            if len(title_key) >= 24 and len(old) >= 24 and (title_key in old or old in title_key):
                return True
        return False
