"""Resolve group aliases and persist per-publication delivery outcomes."""

from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

GROUP = re.compile(r"([^:\s,，;；]+):GroupMessage:([^:\s,，;；]+)")


class InvalidPush(ValueError):
    """Only errors safe to display before creating a post."""


def publish_options(push: object, target: object) -> tuple[bool, str]:
    """Validate plugin-only arguments before a write. Never split a single target."""
    if isinstance(push, str) and push.strip().lower() in ("true", "false"):
        push = push.strip().lower() == "true"
    if not isinstance(push, bool):
        raise InvalidPush("push_to_group 应为 true 或 false。")
    if type(target) is int and target > 0:
        target = str(target)
    if not isinstance(target, str):
        raise InvalidPush("target_group 应为单个群号或群会话标识。")
    target = target.strip()
    if target and not (re.fullmatch(r"[0-9]+", target) or GROUP.fullmatch(target)):
        raise InvalidPush("target_group 只能填写一个群号或 平台:GroupMessage:群号。")
    return push, target


def target_note(result: dict, target: str) -> str:
    """Describe the explicit target separately without exposing any other groups."""

    def matches(destination: str) -> bool:
        return destination == target or (
            ":" not in target and destination.endswith(":GroupMessage:" + target)
        )

    for failure in result.get("failed", ()):
        if matches(failure["target"]):
            return "指定群推送失败，" + failure["error"] + "。"
    if any(matches(dest) for dest in result.get("sent", ())):
        return "指定群通知已提交给平台。"
    if any(matches(dest) for dest in result.get("unchanged", ())):
        return "指定群已发送或正在发送，本次未重复推送。"
    return "指定群未匹配，请核对群号和平台。"


def targets(
    values: list[str], resolve: Callable[[str], str | None], current: str = ""
) -> list[str]:
    """A bare ID and an explicit session denote the same destination where unambiguous."""
    values = list(dict.fromkeys(v.strip() for v in values if v.strip()))
    aliases: dict[str, set[str]] = {}
    for value in values:
        if match := GROUP.fullmatch(value):
            aliases.setdefault(match[2], set()).add(value)
    result: dict[str, None] = {}
    for value in values:
        if GROUP.fullmatch(value) or ":" in value:
            result[value] = None
        elif value in aliases:
            # Never expand an ambiguous number to an extra (third) adapter.
            for alias in values:
                if alias in aliases[value]:
                    result[alias] = None
        elif current.endswith(":GroupMessage:" + value) and GROUP.fullmatch(current):
            result[current] = None
        else:
            result[resolve(value) or value] = None
    return list(result)


class DeliveryLog:
    """SQLite claims survive hot reloads. No message body or raw SDK error is stored."""

    def __init__(self, data: Path):
        self.file = data / "deliveries.db"
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS deliveries(
                url TEXT NOT NULL, destination TEXT NOT NULL, state TEXT NOT NULL,
                reason TEXT NOT NULL, changed INTEGER NOT NULL, attempts INTEGER NOT NULL,
                PRIMARY KEY(url, destination))""")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS deliveries_changed ON deliveries(changed)"
            )

    def prune(self) -> None:
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.execute(
                "DELETE FROM deliveries WHERE changed < ?",
                (int(time.time()) - 86400 * 30,),
            )

    def claim(self, url: str, destination: str, manual: bool = False) -> bool:
        now = int(time.time())
        with closing(sqlite3.connect(self.file)) as conn, conn:
            return bool(
                conn.execute(
                    """INSERT INTO deliveries VALUES(?, ?, 'pending', '', ?, 1)
                ON CONFLICT(url, destination) DO UPDATE SET state='pending',reason='',
                changed=excluded.changed,attempts=attempts+1
                WHERE state='failed' OR (state='pending' AND changed < ?)
                  OR (state='sent' AND ? AND changed < ?)""",
                    (url, destination, now, now - 180, manual, now - 30),
                ).rowcount
            )

    def finish(self, url: str, destination: str, error: str = "") -> None:
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.execute(
                """UPDATE deliveries SET state=?,reason=?,changed=?
                WHERE url=? AND destination=?""",
                (
                    "failed" if error else "sent",
                    error,
                    int(time.time()),
                    url,
                    destination,
                ),
            )

    def failed(self, url: str) -> list[str]:
        with closing(sqlite3.connect(self.file)) as conn:
            return [
                r[0]
                for r in conn.execute(
                    "SELECT destination FROM deliveries WHERE url=? AND state='failed'",
                    (url,),
                )
            ]

    def recent_failures(self) -> list[dict]:
        with closing(sqlite3.connect(self.file)) as conn:
            conn.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in conn.execute("""SELECT url,COUNT(*) AS groups_failed,
                MAX(changed) AS changed FROM deliveries WHERE state='failed'
                GROUP BY url ORDER BY changed DESC LIMIT 12""")
            ]


def delivery_note(result: dict) -> str:
    if result.get("skipped"):
        return "未推送，" + result["skipped"]
    sent = len(result.get("sent", ()))
    failed = len(result.get("failed", ()))
    skipped = len(result.get("unchanged", ()))
    status = ("部分失败" if sent or skipped else "全部失败") if failed else "完成"
    return (
        f"群推送{status}，平台已接收 {sent} 个，失败 {failed} 个，防重跳过 {skipped} 个。"
        + result.get("target_note", "")
    )
