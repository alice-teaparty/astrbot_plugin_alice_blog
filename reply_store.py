"""Durable inbox position, bounded work queue and model budget for one blog."""

from __future__ import annotations

import hashlib
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))


def today() -> str:
    return datetime.now(BEIJING).date().isoformat()


class ReplyStore:
    def __init__(self, directory: Path, url: str):
        key = hashlib.sha256(url.rstrip("/").encode()).hexdigest()[:16]
        self.path = directory / ("replies-" + key + ".db")

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS inbox (
                  singleton INTEGER PRIMARY KEY, mode TEXT NOT NULL, cursor INTEGER,
                  checked INTEGER NOT NULL DEFAULT 0, started INTEGER NOT NULL DEFAULT 0,
                  retry_at INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '');
                INSERT OR IGNORE INTO inbox(singleton,mode) VALUES (1,'off');
                CREATE TABLE IF NOT EXISTS jobs (
                  id INTEGER PRIMARY KEY, phase TEXT NOT NULL, publish INTEGER NOT NULL,
                  attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0,
                  changed INTEGER NOT NULL, draft TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '');
                CREATE INDEX IF NOT EXISTS by_phase ON jobs(phase,id);
                CREATE TABLE IF NOT EXISTS usage (day TEXT PRIMARY KEY, attempts INTEGER NOT NULL);
            """)

    def state(self) -> dict:
        with self.connection() as db:
            return dict(db.execute("SELECT * FROM inbox WHERE singleton=1").fetchone())

    def switch(self, mode: str, baseline: int | None = None) -> None:
        now = int(time.time())
        with self.connection() as db:
            if mode == "off":
                db.execute(
                    "UPDATE jobs SET phase='held',draft='',changed=?,note='自动回信已关闭，留给人工处理。' WHERE phase='queued'",
                    (now,),
                )
            if mode == "off" or baseline is not None:
                db.execute(
                    "UPDATE inbox SET cursor=?,started=?,checked=?,retry_at=0,error=? WHERE singleton=1",
                    (
                        baseline,
                        now if mode != "off" else 0,
                        now if mode != "off" else 0,
                        "",
                    ),
                )
            if mode == "draft":
                db.execute("UPDATE jobs SET publish=0 WHERE phase='queued'")
            db.execute("UPDATE inbox SET mode=? WHERE singleton=1", (mode,))

    def enqueue(self, cursor: int, ids: list[int], auto: bool) -> None:
        now = int(time.time())
        with self.connection() as db:
            db.executemany(
                "INSERT OR IGNORE INTO jobs(id,phase,publish,changed) VALUES(?,'queued',?,?)",
                [(i, int(auto), now) for i in ids],
            )
            db.execute(
                "UPDATE inbox SET cursor=?,checked=?,retry_at=0,error='' WHERE singleton=1",
                (cursor, now),
            )
            db.execute(
                "DELETE FROM jobs WHERE phase!='queued' AND changed<?",
                (now - 30 * 86400,),
            )
            db.execute("DELETE FROM usage WHERE day<?", (today(),))

    def pause(self, retry_at: int, error: str) -> None:
        with self.connection() as db:
            db.execute(
                "UPDATE inbox SET retry_at=?,error=? WHERE singleton=1",
                (retry_at, error),
            )

    def stage(self, cid: int, text: str) -> bool:
        """Save the exact message before sending, including across process restarts."""
        with self.connection() as db:
            result = db.execute(
                "UPDATE jobs SET draft=?,changed=? WHERE id=? AND phase='queued'",
                (text, int(time.time()), cid),
            )
            return result.rowcount == 1

    def ready(self, limit: int, staged_only: bool = False) -> list[int]:
        with self.connection() as db:
            return [
                row[0]
                for row in db.execute(
                    """SELECT id FROM jobs WHERE phase='queued' AND due<=?
                    AND (?=0 OR draft!='') ORDER BY draft='' ASC, id ASC LIMIT ?""",
                    (int(time.time()), int(staged_only), limit),
                )
            ]

    def phases(self, ids: list[int]) -> dict[int, str]:
        """Resolve only the displayed rows from the local queue, in one snapshot."""
        if not ids:
            return {}
        with self.connection() as db:
            db.execute("BEGIN")
            mode, cursor = db.execute(
                "SELECT mode,cursor FROM inbox WHERE singleton=1"
            ).fetchone()
            placeholders = ",".join("?" for _ in ids)
            known = dict(
                db.execute(
                    f"SELECT id, phase FROM jobs WHERE id IN ({placeholders})", ids
                )
            )
            for cid in ids:
                new = mode != "off" and cursor is not None and cid > cursor
                known.setdefault(cid, "waiting" if new else "operator")
            return known

    def pending(self, cid: int) -> dict | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE id=? AND phase='queued'", (cid,)
            ).fetchone()
            return dict(row) if row else None

    def reserve(self, limit: int) -> bool:
        with self.connection() as db:
            result = db.execute(
                "INSERT INTO usage(day,attempts) VALUES (?,1) ON CONFLICT(day) DO UPDATE SET attempts=attempts+1 WHERE attempts<?",
                (today(), limit),
            )
            return result.rowcount == 1

    def finish(self, cid: int, phase: str, note: str = "", draft: str = "") -> None:
        with self.connection() as db:
            db.execute(
                "UPDATE jobs SET phase=?,note=?,draft=?,changed=?,due=0 WHERE id=? AND phase='queued'",
                (phase, note, draft, int(time.time()), cid),
            )

    def handled(self, cid: int, phase: str, note: str) -> None:
        # An operator may act before the next incremental poll. Persist that choice.
        with self.connection() as db:
            db.execute(
                """INSERT INTO jobs(id,phase,publish,changed,note) VALUES (?,?,0,?,?)
                    ON CONFLICT(id) DO UPDATE SET phase=excluded.phase,note=excluded.note,draft='',changed=excluded.changed,due=0
                    WHERE jobs.phase NOT IN ('sent','manual')""",
                (cid, phase, int(time.time()), note),
            )

    def retry(self, cid: int, note: str, draft: str = "") -> None:
        now = int(time.time())
        with self.connection() as db:
            db.execute(
                """UPDATE jobs SET attempts=attempts+1,changed=?,note=?,draft=?,
                phase=CASE WHEN attempts>=2 THEN 'failed' ELSE 'queued' END,
                due=CASE WHEN attempts=0 THEN ? WHEN attempts=1 THEN ? ELSE 0 END
                WHERE id=? AND phase='queued'""",
                (now, note, draft, now + 120, now + 600, cid),
            )

    def report(self) -> dict:
        with self.connection() as db:
            info = dict(db.execute("SELECT * FROM inbox WHERE singleton=1").fetchone())
            info["counts"] = dict(
                db.execute("SELECT phase,count(*) FROM jobs GROUP BY phase")
            )
            info["draft_count"] = db.execute(
                "SELECT COUNT(*) FROM jobs WHERE phase IN ('draft','failed') AND draft<>''"
            ).fetchone()[0]
            row = db.execute(
                "SELECT attempts FROM usage WHERE day=?", (today(),)
            ).fetchone()
            info["used"] = row[0] if row else 0
            info["recent"] = [
                dict(row)
                for row in db.execute(
                    "SELECT id,phase,note,changed,attempts,due FROM jobs ORDER BY changed DESC,id DESC LIMIT 12"
                )
            ]
            return info

    def drafts(self, before: int = 0) -> list[dict]:
        with self.connection() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT id,phase,draft,changed FROM jobs WHERE phase IN ('draft','failed') AND draft<>'' AND (?=0 OR id<?) ORDER BY id DESC LIMIT 21",
                    (before, before),
                )
            ]
