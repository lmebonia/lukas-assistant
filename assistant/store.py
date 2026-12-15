import sqlite3
import threading
from datetime import date
from decimal import Decimal
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cursor (channel TEXT PRIMARY KEY, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS daily_count (day TEXT PRIMARY KEY, n INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pending (
    notif_ts TEXT PRIMARY KEY, conv TEXT NOT NULL, thread_key TEXT NOT NULL, closed INTEGER NOT NULL DEFAULT 0
);
"""


class Store:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._con:
            self._con.executescript(SCHEMA)

    def last_ts(self, channel: str) -> str | None:
        with self._lock:
            row = self._con.execute("SELECT ts FROM cursor WHERE channel=?", (channel,)).fetchone()
        return row[0] if row else None

    def set_last_ts(self, channel: str, ts: str) -> None:
        current = self.last_ts(channel)
        if current is not None and Decimal(ts) <= Decimal(current):
            return
        with self._lock, self._con:
            self._con.execute(
                "INSERT INTO cursor(channel, ts) VALUES(?, ?) ON CONFLICT(channel) DO UPDATE SET ts=excluded.ts",
                (channel, ts),
            )

    def drafts_on(self, day: date) -> int:
        with self._lock:
            row = self._con.execute("SELECT n FROM daily_count WHERE day=?", (day.isoformat(),)).fetchone()
        return row[0] if row else 0

    def count_draft(self, day: date) -> None:
        with self._lock, self._con:
            self._con.execute(
                "INSERT INTO daily_count(day, n) VALUES(?, 1) ON CONFLICT(day) DO UPDATE SET n=n+1",
                (day.isoformat(),),
            )

    def add_pending(self, notif_ts: str, conv: str, thread_key: str) -> None:
        with self._lock, self._con:
            self._con.execute(
                "INSERT OR REPLACE INTO pending(notif_ts, conv, thread_key, closed) VALUES(?, ?, ?, 0)",
                (notif_ts, conv, thread_key),
            )

    def pending_for(self, conv: str, thread_key: str | None) -> list[str]:
        sql = "SELECT notif_ts FROM pending WHERE conv=? AND closed=0"
        args: tuple = (conv,)
        if thread_key is not None:
            sql += " AND thread_key=?"
            args += (thread_key,)
        with self._lock:
            return [r[0] for r in self._con.execute(sql + " ORDER BY notif_ts", args)]

    def close_pending(self, notif_ts: str) -> None:
        with self._lock, self._con:
            self._con.execute("UPDATE pending SET closed=1 WHERE notif_ts=?", (notif_ts,))

    def claim_pending(self, notif_ts: str) -> bool:
        """Atomically takes an open notification; False if it is closed, already taken or unknown."""
        with self._lock, self._con:
            cur = self._con.execute("UPDATE pending SET closed=1 WHERE notif_ts=? AND closed=0", (notif_ts,))
            return cur.rowcount == 1

    def reopen_pending(self, notif_ts: str) -> None:
        with self._lock, self._con:
            self._con.execute("UPDATE pending SET closed=0 WHERE notif_ts=?", (notif_ts,))
