"""Durable delivery receipts. Partial streams or unfinalized .part files are NOT complete."""
from __future__ import annotations
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from .core import Item


def item_key(item: Item) -> str:
    if item.media_key:
        return item.media_key
    # Compatibility with old batch plans and media without a Telegram media ID.
    fields = json.dumps([item.original, item.size, item.date], ensure_ascii=False)
    return "metadata:" + hashlib.sha256(fields.encode("utf-8")).hexdigest()


class DeliveryLedger:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS delivered (
            owner INTEGER NOT NULL,
            source INTEGER NOT NULL,
            message INTEGER NOT NULL,
            media TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            PRIMARY KEY (owner, source, message, media)
        )""")
        self.db.commit()

    def contains(self, owner: int, source: int, item: Item) -> bool:
        return self.db.execute("SELECT 1 FROM delivered WHERE owner=? AND source=? AND message=? AND media=?",
                               (owner, source, item.message_id, item_key(item))).fetchone() is not None

    def mark_delivered(self, owner: int, source: int, items: list[Item]):
        timestamp = datetime.now(timezone.utc).isoformat()
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO delivered VALUES (?, ?, ?, ?, ?)",
                [(owner, source, item.message_id, item_key(item), timestamp) for item in items])

    def count(self, owner: int, source: int | None = None) -> int:
        if source is None:
            return self.db.execute("SELECT COUNT(*) FROM delivered WHERE owner=?", (owner,)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM delivered WHERE owner=? AND source=?", (owner, source)).fetchone()[0]

    def close(self):
        self.db.close()
