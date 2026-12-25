from __future__ import annotations

import asyncio
import hashlib
import mimetypes
import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import aiohttp
from astrbot.api import logger

from .media import download_image, read_limited

try:
    from astrbot.api.star import StarTools
except ImportError:
    StarTools = None


PLUGIN_SOURCE_NAME = "astrbot_plugin_alice_blog"
ASSET_PROTOCOL = "astrbot-meme-asset/v1"


@dataclass
class GroupImageAssetHandle:
    """严格遵循 astrbot_plugin_imgbed_ferry 跨插件受控资源协议的句柄。"""

    source: str
    asset_id: str
    name: str
    mime: str
    size: int
    sha256: str
    issued_at: float
    expires_at: float
    _file_path: Path
    protocol: str = ASSET_PROTOCOL
    metadata: dict[str, Any] = field(default_factory=dict)

    async def read_bytes(self) -> bytes:
        data = await asyncio.to_thread(read_limited, self._file_path, self.size)
        if not data or hashlib.sha256(data).hexdigest() != self.sha256:
            raise ValueError("图片已过期或文件发生变化。")
        return data

    def release(self) -> None:
        # 群聊缓存文件由保留策略统一回收，此处只读不删
        return None


class GroupArchiveStore:
    """轻量级群聊消息与群聊图片记忆库（SQLite + 自动过期清理）。"""

    def __init__(self, data_dir: Path | None = None):
        if data_dir is None:
            if StarTools is not None:
                try:
                    data_dir = Path(StarTools.get_data_dir(PLUGIN_SOURCE_NAME))
                except (AttributeError, RuntimeError, OSError, ValueError):
                    data_dir = Path("data/plugin_data") / PLUGIN_SOURCE_NAME
            else:
                data_dir = Path("data/plugin_data") / PLUGIN_SOURCE_NAME
        self.data_dir = Path(data_dir)
        self.media_dir = self.data_dir / "group_media"
        self.db_path = self.data_dir / "group_archive.db"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # sqlite3's own context manager commits or rolls back but leaves the file open.
        with closing(sqlite3.connect(self.db_path, timeout=3)) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS group_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    umo TEXT NOT NULL,
                    sender_id TEXT DEFAULT '',
                    sender_name TEXT DEFAULT '',
                    text TEXT DEFAULT '',
                    created_ts REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_gm_group_ts ON group_messages(group_id, created_ts);

                CREATE TABLE IF NOT EXISTS group_images (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    image_id TEXT UNIQUE NOT NULL,
                    group_id TEXT NOT NULL,
                    umo TEXT NOT NULL,
                    sender_id TEXT DEFAULT '',
                    sender_name TEXT DEFAULT '',
                    context_text TEXT DEFAULT '',
                    local_path TEXT NOT NULL,
                    mime TEXT DEFAULT 'image/jpeg',
                    size INTEGER DEFAULT 0,
                    sha256 TEXT DEFAULT '',
                    uploaded_url TEXT DEFAULT '',
                    vision_caption TEXT DEFAULT '',
                    created_ts REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_gm_scope ON group_messages(umo, created_ts);
                CREATE INDEX IF NOT EXISTS idx_gi_scope ON group_images(umo, created_ts);
                CREATE INDEX IF NOT EXISTS idx_gm_time ON group_messages(created_ts);
                CREATE INDEX IF NOT EXISTS idx_gi_time ON group_images(created_ts);
                CREATE INDEX IF NOT EXISTS idx_gi_group_ts ON group_images(group_id, created_ts);
                """
            )
            # 兼容旧库自动补齐 vision_caption 列
            cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(group_images)").fetchall()
            }
            if "vision_caption" not in cols:
                conn.execute(
                    "ALTER TABLE group_images ADD COLUMN vision_caption TEXT DEFAULT ''"
                )

    def _guess_ext(self, mime: str, fallback_name: str = "") -> str:
        if fallback_name and "." in fallback_name:
            ext = Path(fallback_name).suffix.lower()
            if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"):
                return ext
        ext = mimetypes.guess_extension(mime or "") or ".jpg"
        return ".jpg" if ext == ".jpe" else ext

    def _sniff_mime(self, data: bytes, fallback: str = "image/jpeg") -> str:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if data.startswith((b"GIF87a", b"GIF89a")):
            return "image/gif"
        if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            return "image/webp"
        if data.startswith(b"BM"):
            return "image/bmp"
        if data[4:12] in (b"ftypavif", b"ftypavis"):
            return "image/avif"
        return fallback

    @staticmethod
    def clean_text(value: str) -> str:
        return re.sub(
            r"\[(?:QQ\s*component\s*\|[^\]]*|QQ图片|图片|image|表情)\]",
            "",
            value,
            flags=re.IGNORECASE,
        ).strip()

    def _execute_write(self, sql: str, params: tuple[Any, ...]) -> None:
        with self._connect() as conn:
            conn.execute(sql, params)

    def _recent_messages(
        self, group_id: str, umo: str, since: float
    ) -> list[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                """SELECT sender_name, text FROM group_messages
                   WHERE group_id = ? AND umo = ? AND created_ts >= ? AND text != ''
                   ORDER BY created_ts DESC, id DESC LIMIT 3""",
                (group_id, umo, since),
            ).fetchall()

    def _persist_image(self, path: Path, data: bytes, row: tuple[Any, ...]) -> None:
        # The worker owns both writes, so cancellation cannot split the file and its row.
        saved = False
        try:
            path.write_bytes(data)
            self._execute_write(
                """INSERT INTO group_images
                   (image_id, group_id, umo, sender_id, sender_name, context_text, local_path, mime, size, sha256, created_ts, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                row,
            )
            saved = True
        finally:
            if not saved:
                with suppress(OSError):
                    path.unlink(missing_ok=True)

    async def record_group_event(
        self,
        event: Any,
        *,
        allowed_groups: set[str] | None = None,
        save_images: bool = True,
        max_image_bytes: int = 8 * 1024 * 1024,
    ) -> list[str]:
        group_id = str(event.get_group_id() or "").strip()
        if not group_id:
            return []
        umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
        if (
            allowed_groups
            and group_id not in allowed_groups
            and umo not in allowed_groups
        ):
            return []

        sender_id = str(event.get_sender_id() or "").strip()
        sender_name = str(event.get_sender_name() or sender_id or "群友").strip()[:40]
        text = self.clean_text(str(event.get_message_str() or ""))
        now_ts = time.time()
        now_dt = datetime.now(timezone.utc).astimezone()
        now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")

        if text and not text.startswith("/"):
            await asyncio.to_thread(
                self._execute_write,
                """INSERT INTO group_messages (group_id, umo, sender_id, sender_name, text, created_ts, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (group_id, umo, sender_id, sender_name, text[:600], now_ts, now_str),
            )

        if not save_images:
            return []

        chain = event.get_messages() or []
        img_components = [c for c in chain if c.__class__.__name__.lower() == "image"]
        if not img_components:
            return []

        day_dir = self.media_dir / now_dt.strftime("%Y-%m-%d")
        await asyncio.to_thread(day_dir.mkdir, parents=True, exist_ok=True)

        saved_image_ids: list[str] = []
        clean_ctx = text
        if not clean_ctx:
            try:
                recent_rows = await asyncio.to_thread(
                    self._recent_messages, group_id, umo, now_ts - 90
                )
                snippets = []
                for rr in reversed(recent_rows):
                    t_part = self.clean_text(rr["text"] or "")
                    if t_part:
                        snippets.append(f"{rr['sender_name']}:{t_part[:45]}")
                clean_ctx = " / ".join(snippets)
            except sqlite3.Error:
                clean_ctx = ""

        for comp in img_components:
            try:
                raw_bytes = await self._extract_image_bytes(comp, max_image_bytes)
                if not raw_bytes:
                    continue
                digest = hashlib.sha256(raw_bytes).hexdigest()
                mime = self._sniff_mime(raw_bytes, fallback="")
                if not mime:
                    continue
                ext = self._guess_ext(mime)
                scope = hashlib.sha256(
                    f"{umo}|{group_id}|{uuid4()}".encode()
                ).hexdigest()[:16]
                image_id = f"img_{now_dt.strftime('%m%d_%H%M%S')}_{scope}"
                file_path = day_dir / f"{image_id}{ext}"
                await asyncio.to_thread(
                    self._persist_image,
                    file_path,
                    raw_bytes,
                    (
                        image_id,
                        group_id,
                        umo,
                        sender_id,
                        sender_name,
                        clean_ctx[:200],
                        str(file_path),
                        mime,
                        len(raw_bytes),
                        digest,
                        now_ts,
                        now_str,
                    ),
                )
                saved_image_ids.append(image_id)
            except (
                OSError,
                ValueError,
                RuntimeError,
                TypeError,
                sqlite3.Error,
                aiohttp.ClientError,
            ) as e:
                logger.debug(f"[alice_blog] 采集群聊图片失败: {type(e).__name__}")
        return saved_image_ids

    def set_vision_caption(self, image_id: str, caption: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE group_images SET vision_caption = ? WHERE image_id = ?",
                ((caption or "").strip()[:240], image_id.strip()),
            )

    async def _extract_image_bytes(self, comp: Any, max_bytes: int) -> bytes:
        for attr in ("url", "file", "path"):
            value = str(getattr(comp, attr, "") or "").strip()
            if not value:
                continue
            if value.startswith(("http://", "https://")):
                return await download_image(value, max_bytes)
            if value.startswith("base64://") and len(value) > max_bytes * 4 // 3 + 16:
                return b""
            if len(value) < 4096:
                path = Path(value.removeprefix("file://"))
                if path.is_absolute() and path.is_file():
                    return await asyncio.to_thread(read_limited, path, max_bytes)
        if hasattr(comp, "convert_to_file_path"):
            try:
                local = await asyncio.wait_for(comp.convert_to_file_path(), timeout=15)
            except Exception as exc:  # noqa: BLE001 - adapters use different media conversion errors
                logger.debug(f"[alice_blog] 平台图片转换失败：{type(exc).__name__}")
                return b""
            if local:
                return await asyncio.to_thread(
                    read_limited, Path(str(local)), max_bytes
                )
        return b""

    def cleanup_expired(self, retention_days: int = 3) -> int:
        cutoff = time.time() - max(1, retention_days) * 86400
        removed = 0
        with self._connect() as conn:
            old_imgs = conn.execute(
                "SELECT image_id, local_path FROM group_images WHERE created_ts < ?",
                (cutoff,),
            ).fetchall()
            expired = []
            for r in old_imgs:
                try:
                    path = Path(r["local_path"])
                    if (
                        path.resolve().is_relative_to(self.media_dir.resolve())
                        and path.is_file()
                    ):
                        path.unlink(missing_ok=True)
                        removed += 1
                    expired.append((r["image_id"], cutoff))
                except OSError as exc:
                    logger.warning(
                        f"[alice_blog] 清理缓存图片失败，稍后重试：{type(exc).__name__}"
                    )
            conn.executemany(
                "DELETE FROM group_images WHERE image_id=? AND created_ts < ?", expired
            )
            conn.execute("DELETE FROM group_messages WHERE created_ts < ?", (cutoff,))
        return removed

    def get_recap(
        self,
        *,
        hours: int = 24,
        group_id: str = "",
        max_messages: int = 80,
        max_images: int = 25,
        umo: str = "",
    ) -> dict[str, Any]:
        conditions = ["created_ts >= ?"]
        args: list[Any] = [time.time() - max(1, min(168, hours)) * 3600]
        if group_id:
            conditions.append("group_id = ?")
            args.append(group_id)
        if umo:
            conditions.append("umo = ?")
            args.append(umo)
        tail = (
            " WHERE "
            + " AND ".join(conditions)
            + " ORDER BY created_ts DESC, id DESC LIMIT ?"
        )
        with self._connect() as conn:
            msgs = conn.execute(
                "SELECT group_id, sender_name, text, created_at FROM group_messages"
                + tail,
                (*args, max(1, max_messages)),
            ).fetchall()
            imgs = conn.execute(
                "SELECT image_id, group_id, sender_name, context_text, uploaded_url, vision_caption, created_at FROM group_images"
                + tail,
                (*args, max(1, max_images)),
            ).fetchall()
        messages = [
            dict(row, text=self.clean_text(row["text"] or "")) for row in reversed(msgs)
        ]
        images = [
            dict(row, context_text=self.clean_text(row["context_text"] or ""))
            for row in reversed(imgs)
        ]
        return {"messages": [m for m in messages if m["text"]], "images": images}

    def get_image_record(self, image_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM group_images WHERE image_id = ?", (image_id.strip(),)
            ).fetchone()
            return dict(row) if row else None

    def mark_image_uploaded(self, image_id: str, url: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE group_images SET uploaded_url = ? WHERE image_id = ?",
                (url, image_id.strip()),
            )

    def resolve_umo_for_group(self, group_id: str) -> str | None:
        gid = group_id.strip()
        if ":" in gid:
            return gid
        with self._connect() as conn:
            row = conn.execute(
                "SELECT umo FROM group_messages WHERE group_id = ? AND umo != '' ORDER BY id DESC LIMIT 1",
                (gid,),
            ).fetchone()
            if row and row["umo"]:
                return str(row["umo"])
            row2 = conn.execute(
                "SELECT umo FROM group_images WHERE group_id = ? AND umo != '' ORDER BY id DESC LIMIT 1",
                (gid,),
            ).fetchone()
            if row2 and row2["umo"]:
                return str(row2["umo"])
        return f"default:GroupMessage:{gid}"

    def build_asset_handle(
        self, record: dict[str, Any]
    ) -> GroupImageAssetHandle | None:
        p = Path(str(record.get("local_path") or ""))
        if not p.resolve().is_relative_to(self.media_dir.resolve()):
            return None
        data = read_limited(p, 8 * 1024 * 1024)
        if not data:
            return None
        now = time.time()
        digest = hashlib.sha256(data).hexdigest()
        return GroupImageAssetHandle(
            source=PLUGIN_SOURCE_NAME,
            asset_id=str(record["image_id"]),
            name=p.name,
            mime=str(record.get("mime") or "image/jpeg"),
            size=len(data),
            sha256=digest,
            issued_at=now,
            expires_at=now + 600,
            _file_path=p,
            metadata={
                "group_id": record.get("group_id", ""),
                "sender_name": record.get("sender_name", ""),
            },
        )

    def get_summary_stats(self) -> dict[str, Any]:
        since_24h = time.time() - 86400
        with self._connect() as conn:
            msg_24h = conn.execute(
                "SELECT COUNT(*) FROM group_messages WHERE created_ts >= ?",
                (since_24h,),
            ).fetchone()[0]
            img_24h = conn.execute(
                "SELECT COUNT(*) FROM group_images WHERE created_ts >= ?", (since_24h,)
            ).fetchone()[0]
            groups = [
                r[0]
                for r in conn.execute(
                    "SELECT group_id FROM (SELECT group_id, MAX(created_ts) AS ts FROM group_messages GROUP BY group_id UNION ALL SELECT group_id, MAX(created_ts) FROM group_images GROUP BY group_id) GROUP BY group_id ORDER BY MAX(ts) DESC LIMIT 50"
                ).fetchall()
            ]
            recent_imgs = [
                dict(r)
                for r in conn.execute(
                    "SELECT image_id, group_id, sender_name, context_text, uploaded_url, vision_caption, created_at FROM group_images ORDER BY id DESC LIMIT 12"
                ).fetchall()
            ]
        return {
            "messages_24h": msg_24h,
            "images_24h": img_24h,
            "known_groups": groups,
            "recent_images": recent_imgs,
        }
