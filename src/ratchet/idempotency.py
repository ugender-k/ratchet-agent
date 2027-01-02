"""Idempotency log (SQLite). Before a mutating tool runs, look up its key; a prior success is returned, not re-executed.

key = sha256(task_id | tool | canonical args | epoch). `epoch` is the number of mutations already applied in this task, so
(a) a replay after a crash between "tool ran" and "checkpoint saved" re-uses the cached result (same epoch, same key), while
(b) a legitimately repeated call after other changes (edit A->B, revert, edit A->B again) has a new epoch and runs again."""
import hashlib
import json
import sqlite3
import threading
from pathlib import Path

from .tools.toolbox import ToolResult


def make_key(task_id: str, tool: str, args: dict, epoch: int) -> str:
    blob = json.dumps([task_id, tool, args, epoch], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


class IdempotencyLog:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        self._db.execute("CREATE TABLE IF NOT EXISTS calls (key TEXT PRIMARY KEY, tool TEXT, result TEXT, ts REAL DEFAULT (strftime('%s','now')))")
        self._db.execute("CREATE TABLE IF NOT EXISTS intents (key TEXT PRIMARY KEY, expect TEXT)")
        self._db.commit()

    def intent(self, key: str) -> str | None:
        """What an earlier, unfinished attempt at this call said it was about to do."""
        with self._lock:
            row = self._db.execute("SELECT expect FROM intents WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def begin(self, key: str, expect: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO intents (key, expect) VALUES (?,?)", (key, expect))
            self._db.commit()

    def get(self, key: str) -> ToolResult | None:
        with self._lock:
            row = self._db.execute("SELECT result FROM calls WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        r = ToolResult.from_dict(json.loads(row[0]))
        r.cached = True
        return r

    def put(self, key: str, tool: str, result: ToolResult) -> None:
        if not result.ok:  # only successes are replayed; failures must be free to retry
            return
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO calls (key, tool, result) VALUES (?,?,?)", (key, tool, json.dumps(result.to_dict())))
            self._db.commit()
