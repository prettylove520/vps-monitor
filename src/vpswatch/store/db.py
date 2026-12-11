"""SQLite access: one shared connection, serialised by a lock, WAL mode, numbered migrations."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from importlib import resources
from pathlib import Path
from typing import Any


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=15)
        self._conn.row_factory = sqlite3.Row
        for pragma in ("journal_mode=WAL", "foreign_keys=ON", "synchronous=NORMAL", "busy_timeout=15000"):
            self._conn.execute(f"PRAGMA {pragma}")
        self._lock = threading.RLock()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def all(self, sql: str, args: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    def one(self, sql: str, args: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, args).fetchone()

    def version(self) -> int:
        return int(self.one("PRAGMA user_version")[0])  # type: ignore[index]

    def migrate(self) -> int:
        """Apply migrations/NNN_*.sql above the stored version. Published files are never edited."""
        files = sorted(
            (f for f in resources.files("vpswatch.store.migrations").iterdir() if f.name.endswith(".sql")),
            key=lambda f: int(f.name.split("_", 1)[0]),
        )
        with self._lock:
            for file in files:
                number = int(file.name.split("_", 1)[0])
                if number <= self.version():
                    continue
                try:
                    self._conn.executescript(
                        f"BEGIN;\n{file.read_text('utf-8')}\nPRAGMA user_version={number};\nCOMMIT;"
                    )
                except sqlite3.Error:
                    if self._conn.in_transaction:
                        self._conn.execute("ROLLBACK")
                    raise
        return self.version()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
