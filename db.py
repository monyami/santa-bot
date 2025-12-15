from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Participant:
    tg_id: int
    username: str | None
    name: str
    wishes: str
    registered_at: str


class SantaDB:
    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS participants (
                  tg_id         INTEGER PRIMARY KEY,
                  username      TEXT,
                  name          TEXT NOT NULL,
                  wishes        TEXT NOT NULL,
                  registered_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS draws (
                  draw_id     TEXT NOT NULL,
                  giver_id    INTEGER NOT NULL,
                  receiver_id INTEGER NOT NULL,
                  created_at  TEXT NOT NULL,
                  PRIMARY KEY (draw_id, giver_id),
                  FOREIGN KEY (giver_id) REFERENCES participants(tg_id) ON DELETE CASCADE,
                  FOREIGN KEY (receiver_id) REFERENCES participants(tg_id) ON DELETE CASCADE
                );
                """
            )

    def upsert_participant(self, tg_id: int, username: str | None, name: str, wishes: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO participants (tg_id, username, name, wishes, registered_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(tg_id) DO UPDATE SET
                  username=excluded.username,
                  name=excluded.name,
                  wishes=excluded.wishes;
                """,
                (tg_id, username, name, wishes, utc_now_iso()),
            )

    def get_participant(self, tg_id: int) -> Participant | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT tg_id, username, name, wishes, registered_at FROM participants WHERE tg_id=?;",
                (tg_id,),
            ).fetchone()
        if not row:
            return None
        return Participant(**dict(row))

    def list_participants(self) -> list[Participant]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT tg_id, username, name, wishes, registered_at FROM participants ORDER BY registered_at ASC;"
            ).fetchall()
        return [Participant(**dict(r)) for r in rows]

    def delete_all(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM draws;")
            conn.execute("DELETE FROM participants;")

    def create_draw(self, pairs: Iterable[tuple[int, int]]) -> str:
        draw_id = uuid.uuid4().hex
        created_at = utc_now_iso()
        with self._connect() as conn:
            conn.executemany(
                "INSERT INTO draws (draw_id, giver_id, receiver_id, created_at) VALUES (?, ?, ?, ?);",
                [(draw_id, giver, receiver, created_at) for giver, receiver in pairs],
            )
        return draw_id

    def get_draw_pairs(self, draw_id: str) -> list[tuple[int, int]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT giver_id, receiver_id FROM draws WHERE draw_id=? ORDER BY giver_id ASC;",
                (draw_id,),
            ).fetchall()
        return [(int(r["giver_id"]), int(r["receiver_id"])) for r in rows]


