from __future__ import annotations

import hashlib
import mimetypes
import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp

from astrbot.api import logger

try:
    from astrbot.api.star import StarTools
except Exception:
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
        return self._file_path.read_bytes()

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
                except Exception:
                    data_dir = Path("data/plugin_data") / PLUGIN_SOURCE_NAME
            else:
                data_dir = Path("data/plugin_data") / PLUGIN_SOURCE_NAME
        self.data_dir = Path(data_dir)
        self.media_dir = self.data_dir / "group_media"
        self.db_path = self.data_dir / "group_archive.db"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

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
                CREATE INDEX IF NOT EXISTS idx_gi_group_ts ON group_images(group_id, created_ts);
                """
            )
            # 兼容旧库自动补齐 vision_caption 列
            cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(group_images)").fetchall()
            }
            if "vision_caption" not in cols:
                conn.execute("ALTER TABLE group_images ADD COLUMN vision_caption TEXT DEFAULT ''")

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
        return fallback

    async def record_group_event(
        self,
        event: Any,
        *,
        allowed_groups: set[str] | None = None,
        save_images: bool = True,
        max_image_bytes: int = 8 * 1024 * 1024,
    ) -> None:
        group_id = str(event.get_group_id() or "").strip()
        if not group_id:
            return
        umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
        if allowed_groups and group_id not in allowed_groups and umo not in allowed_groups:
            return

        sender_id = str(event.get_sender_id() or "").strip()
        sender_name = str(event.get_sender_name() or sender_id or "群友").strip()[:40]
        text = str(event.get_message_str() or "").strip()
        now_ts = time.time()
        now_dt = datetime.now()
        now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")

        if text and not text.startswith("/"):
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO group_messages (group_id, umo, sender_id, sender_name, text, created_ts, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (group_id, umo, sender_id, sender_name, text[:600], now_ts, now_str),
                )

        if not save_images:
            return

        chain = event.get_messages() or []
        img_components = [
            c for c in chain if c.__class__.__name__.lower() == "image"
        ]
        if not img_components:
            return

        day_dir = self.media_dir / now_dt.strftime("%Y-%m-%d")
        day_dir.mkdir(parents=True, exist_ok=True)

        saved_image_ids: list[str] = []
        clean_ctx = re.sub(r"\[(?:QQ\s*component\|[^\]]*|图片|image|表情)\]", "", text, flags=re.I).strip()
        if not clean_ctx:
            try:
                with self._connect() as conn:
                    recent_rows = conn.execute(
                        """
                        SELECT sender_name, text FROM group_messages
                        WHERE group_id = ? AND created_ts >= ? AND text != ''
                        ORDER BY created_ts DESC LIMIT 3
                        """,
                        (group_id, now_ts - 90),
                    ).fetchall()
                snippets = []
                for rr in reversed(recent_rows):
                    t_part = re.sub(r"\[(?:QQ\s*component\|[^\]]*|图片|image|表情)\]", "", str(rr["text"] or ""), flags=re.I).strip()
                    if t_part:
                        snippets.append(f"{rr['sender_name']}:{t_part[:45]}")
                clean_ctx = " / ".join(snippets)
            except Exception:
                clean_ctx = ""

        for idx, comp in enumerate(img_components):
            try:
                raw_bytes = await self._extract_image_bytes(comp, max_image_bytes)
                if not raw_bytes or len(raw_bytes) < 512:
                    continue
                digest = hashlib.sha256(raw_bytes).hexdigest()
                mime = self._sniff_mime(raw_bytes)
                ext = self._guess_ext(mime, str(getattr(comp, "file", "") or ""))
                image_id = f"img_{now_dt.strftime('%m%d_%H%M%S')}_{digest[:4]}"
                if idx > 0:
                    image_id = f"{image_id}_{idx}"
                file_path = day_dir / f"{image_id}{ext}"
                file_path.write_bytes(raw_bytes)

                with self._connect() as conn:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO group_images
                        (image_id, group_id, umo, sender_id, sender_name, context_text, local_path, mime, size, sha256, created_ts, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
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
            except Exception as e:
                logger.debug(f"[alice_blog] 采集群聊图片失败: {e}")
        return saved_image_ids

    def set_vision_caption(self, image_id: str, caption: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE group_images SET vision_caption = ? WHERE image_id = ?",
                ((caption or "").strip()[:240], image_id.strip()),
            )

    async def _extract_image_bytes(self, comp: Any, max_bytes: int) -> bytes:
        # 1. 优先用 AstrBot Image 组件自带的 convert_to_file_path()
        if hasattr(comp, "convert_to_file_path"):
            try:
                local = await comp.convert_to_file_path()
                if local:
                    p = Path(str(local))
                    if p.is_file() and p.stat().st_size <= max_bytes:
                        return p.read_bytes()
            except Exception:
                pass

        # 2. 回退直接读本地路径或下载 URL
        for attr in ("url", "file", "path"):
            val = str(getattr(comp, attr, "") or "").strip()
            if not val:
                continue
            if val.startswith(("http://", "https://")):
                timeout = aiohttp.ClientTimeout(total=15)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.get(val) as resp:
                        if resp.status == 200:
                            data = await resp.read()
                            if len(data) <= max_bytes:
                                return data
            else:
                p = Path(val.replace("file:///", "").replace("file://", ""))
                if p.is_file() and p.stat().st_size <= max_bytes:
                    return p.read_bytes()
        return b""

    def cleanup_expired(self, retention_days: int = 3) -> int:
        cutoff = time.time() - max(1, retention_days) * 86400
        removed = 0
        with self._connect() as conn:
            old_imgs = conn.execute(
                "SELECT local_path FROM group_images WHERE created_ts < ?", (cutoff,)
            ).fetchall()
            for r in old_imgs:
                try:
                    p = Path(r["local_path"])
                    if p.is_file():
                        p.unlink()
                        removed += 1
                except Exception:
                    pass
            conn.execute("DELETE FROM group_images WHERE created_ts < ?", (cutoff,))
            conn.execute("DELETE FROM group_messages WHERE created_ts < ?", (cutoff,))
        return removed

    def get_recap(
        self,
        *,
        hours: int = 24,
        group_id: str = "",
        max_messages: int = 80,
        max_images: int = 25,
    ) -> dict[str, Any]:
        since = time.time() - max(1, min(168, hours)) * 3600
        with self._connect() as conn:
            if group_id:
                msgs = conn.execute(
                    """
                    SELECT group_id, sender_name, text, created_at
                    FROM group_messages
                    WHERE created_ts >= ? AND group_id = ?
                    ORDER BY created_ts DESC LIMIT ?
                    """,
                    (since, group_id, max_messages),
                ).fetchall()
                imgs = conn.execute(
                    """
                    SELECT image_id, group_id, sender_name, context_text, uploaded_url, created_at
                    FROM group_images
                    WHERE created_ts >= ? AND group_id = ?
                    ORDER BY created_ts DESC LIMIT ?
                    """,
                    (since, group_id, max_images),
                ).fetchall()
            else:
                msgs = conn.execute(
                    """
                    SELECT group_id, sender_name, text, created_at
                    FROM group_messages
                    WHERE created_ts >= ?
                    ORDER BY created_ts DESC LIMIT ?
                    """,
                    (since, max_messages),
                ).fetchall()
                imgs = conn.execute(
                    """
                    SELECT image_id, group_id, sender_name, context_text, uploaded_url, created_at
                    FROM group_images
                    WHERE created_ts >= ?
                    ORDER BY created_ts DESC LIMIT ?
                    """,
                    (since, max_images),
                ).fetchall()

        msgs_list = [dict(r) for r in reversed(msgs)]
        imgs_list = [dict(r) for r in reversed(imgs)]
        return {"messages": msgs_list, "images": imgs_list}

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

    def build_asset_handle(self, record: dict[str, Any]) -> GroupImageAssetHandle | None:
        p = Path(str(record.get("local_path") or ""))
        if not p.is_file():
            return None
        data = p.read_bytes()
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
                "SELECT COUNT(*) FROM group_messages WHERE created_ts >= ?", (since_24h,)
            ).fetchone()[0]
            img_24h = conn.execute(
                "SELECT COUNT(*) FROM group_images WHERE created_ts >= ?", (since_24h,)
            ).fetchone()[0]
            groups = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT group_id FROM group_messages ORDER BY id DESC LIMIT 20"
                ).fetchall()
            ]
            recent_imgs = [
                dict(r)
                for r in conn.execute(
                    "SELECT image_id, group_id, sender_name, context_text, uploaded_url, created_at FROM group_images ORDER BY id DESC LIMIT 12"
                ).fetchall()
            ]
        return {
            "messages_24h": msg_24h,
            "images_24h": img_24h,
            "known_groups": groups,
            "recent_images": recent_imgs,
        }
