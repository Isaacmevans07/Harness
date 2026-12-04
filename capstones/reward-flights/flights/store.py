"""SQLite persistence: response cache, API call budget, and alert de-duplication.

SQLite is the right default for personal agents: a single file, zero setup,
ACID transactions, built into Python. Three jobs here:

1. CACHE responses for a few hours. Reward availability changes, but not every
   minute; re-asking the same question 10 times in a chat shouldn't cost 10 calls.
2. BUDGET API calls per UTC day (seats.aero Pro allows 1,000; we stop at 900).
3. REMEMBER what we've already alerted on, so a scheduled scan only notifies
   you about NEW availability instead of spamming the same seats every hour.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .models import AwardOption

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, fetched_at REAL NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seen (option_key TEXT PRIMARY KEY, first_seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS api_calls (day TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""


class Store:
    def __init__(self, path: str | Path = "flights.sqlite", daily_call_limit: int = 900):
        self.path = Path(path)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.daily_call_limit = daily_call_limit

    # ---- cache
    def get_cached(self, key: str, ttl_s: float) -> list[AwardOption] | None:
        row = self.db.execute("SELECT fetched_at, payload FROM cache WHERE key = ?", (key,)).fetchone()
        if not row or time.time() - row[0] > ttl_s:
            return None
        return [AwardOption(**{**d, "airlines": tuple(d["airlines"])}) for d in json.loads(row[1])]

    def put_cache(self, key: str, options: list[AwardOption]) -> None:
        payload = json.dumps([asdict(o) for o in options])
        with self.db:  # transaction
            self.db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (key, time.time(), payload))

    # ---- API budget
    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")  # seats.aero resets at midnight UTC

    def calls_today(self) -> int:
        row = self.db.execute("SELECT n FROM api_calls WHERE day = ?", (self._today(),)).fetchone()
        return row[0] if row else 0

    def record_call(self) -> None:
        if self.calls_today() >= self.daily_call_limit:
            raise RuntimeError(f"Local safety limit of {self.daily_call_limit} API calls today reached.")
        with self.db:
            self.db.execute(
                "INSERT INTO api_calls VALUES (?, 1) ON CONFLICT(day) DO UPDATE SET n = n + 1", (self._today(),)
            )

    # ---- alerts
    def new_options(self, options: list[AwardOption]) -> list[AwardOption]:
        """Return only options never seen before, and remember them."""
        fresh = []
        with self.db:
            for o in options:
                cur = self.db.execute("INSERT OR IGNORE INTO seen VALUES (?, ?)", (o.key, time.time()))
                if cur.rowcount == 1:
                    fresh.append(o)
        return fresh
