from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp

from astrbot.api import logger

try:
    from astrbot.api.star import StarTools
except Exception:
    StarTools = None


PLUGIN_NAME = "astrbot_plugin_alice_blog"


class MemeService:
    """
    表情包引擎 2.0：
    1. magpie_ferry: 联动 astrbot_plugin_meme_magpie 语义检索 + astrbot_plugin_imgbed_ferry 压缩上传图床
    2. builtin_pool: 通用情绪标签表情包池（零外部依赖，支持可视化增删改、筛选与坏链检测）
    3. auto: 优先 magpie_ferry，不可用或无命中时自动平滑降级到 builtin_pool
    4. 增强能力：
       - 近期防复读队列（自动跳过最近 18 次用过的图）
       - SQLite Magpie 图床直链映射缓存（二次命中 0ms 秒出，统计使用次数与热门榜）
       - 批量坏链检测 & 群图一键收编进通用池
    """

    def __init__(self, context: Any, config: dict[str, Any], data_dir: Path | None = None):
        self.context = context
        self.config = config
        self._recent_ids: deque[str] = deque(maxlen=18)

        if data_dir is None:
            if StarTools is not None:
                try:
                    data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))
                except Exception:
                    data_dir = Path("data/plugin_data") / PLUGIN_NAME
            else:
                data_dir = Path("data/plugin_data") / PLUGIN_NAME
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "meme_cache.db"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meme_usage_cache (
                    emoji_id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    caption TEXT DEFAULT '',
                    work TEXT DEFAULT '',
                    character TEXT DEFAULT '',
                    emotion TEXT DEFAULT '',
                    use_count INTEGER DEFAULT 1,
                    last_used_ts REAL NOT NULL,
                    last_used_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_muc_ts ON meme_usage_cache(last_used_ts DESC);
                """
            )

    def _get_plugin_instance(self, plugin_name: str) -> Any | None:
        try:
            meta = self.context.get_registered_star(plugin_name)
            if not meta:
                return None
            return getattr(meta, "star_cls", None) or getattr(meta, "star", None)
        except Exception as e:
            logger.debug(f"[alice_blog] 获取插件 {plugin_name} 失败: {e}")
            return None

    def get_builtin_pool(self) -> list[dict[str, Any]]:
        raw = self.config.get("builtin_meme_pool", "[]")
        if isinstance(raw, list):
            return raw
        try:
            parsed = json.loads(str(raw or "[]"))
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []

    def save_builtin_pool(self, items: list[dict[str, Any]]) -> None:
        self.config["builtin_meme_pool"] = json.dumps(items, ensure_ascii=False, indent=2)
        if hasattr(self.config, "save_config"):
            self.config.save_config()

    def add_to_builtin_pool(self, item: dict[str, Any]) -> list[dict[str, Any]]:
        pool = self.get_builtin_pool()
        url = str(item.get("url") or "").strip()
        if not url:
            return pool
        # 若同 URL 已存在则更新，否则追加
        updated = False
        for i, existing in enumerate(pool):
            if str(existing.get("url") or "").strip() == url:
                pool[i] = {**existing, **item}
                updated = True
                break
        if not updated:
            pool.append(item)
        self.save_builtin_pool(pool)
        return pool

    def list_cloud_cache(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT emoji_id, url, caption, work, character, emotion, use_count, last_used_at
                FROM meme_usage_cache
                ORDER BY last_used_ts DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_cached_url(self, emoji_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM meme_usage_cache WHERE emoji_id = ?", (str(emoji_id),)
            ).fetchone()
            return dict(row) if row else None

    def upsert_cloud_cache(
        self,
        *,
        emoji_id: str,
        url: str,
        caption: str = "",
        work: str = "",
        character: str = "",
        emotion: str = "",
    ) -> None:
        now_ts = time.time()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO meme_usage_cache (emoji_id, url, caption, work, character, emotion, use_count, last_used_ts, last_used_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(emoji_id) DO UPDATE SET
                    url=excluded.url,
                    caption=CASE WHEN excluded.caption != '' THEN excluded.caption ELSE meme_usage_cache.caption END,
                    work=CASE WHEN excluded.work != '' THEN excluded.work ELSE meme_usage_cache.work END,
                    character=CASE WHEN excluded.character != '' THEN excluded.character ELSE meme_usage_cache.character END,
                    emotion=CASE WHEN excluded.emotion != '' THEN excluded.emotion ELSE meme_usage_cache.emotion END,
                    use_count=meme_usage_cache.use_count + 1,
                    last_used_ts=excluded.last_used_ts,
                    last_used_at=excluded.last_used_at
                """,
                (str(emoji_id), url, caption, work, character, emotion, now_ts, now_str),
            )

    def delete_cloud_cache(self, emoji_id: str = "") -> int:
        with self._connect() as conn:
            if emoji_id:
                cur = conn.execute(
                    "DELETE FROM meme_usage_cache WHERE emoji_id = ?", (str(emoji_id),)
                )
            else:
                cur = conn.execute("DELETE FROM meme_usage_cache")
            return cur.rowcount or 0

    def get_status(self) -> dict[str, Any]:
        magpie = self._get_plugin_instance("astrbot_plugin_meme_magpie")
        ferry = self._get_plugin_instance("astrbot_plugin_imgbed_ferry")
        pool = self.get_builtin_pool()
        with self._connect() as conn:
            cache_cnt = conn.execute("SELECT COUNT(*) FROM meme_usage_cache").fetchone()[0]
        return {
            "mode": self.config.get("meme_mode", "auto"),
            "magpie_available": bool(
                magpie
                and hasattr(magpie, "search_meme_candidates")
                and hasattr(magpie, "export_meme_asset")
            ),
            "ferry_available": bool(ferry and hasattr(ferry, "upload_asset")),
            "builtin_pool_count": len(pool),
            "cloud_cache_count": cache_cnt,
            "imgbed_folder": self.config.get("imgbed_folder", "alice-blog/memes"),
        }

    async def check_pool_health(self) -> list[dict[str, Any]]:
        """并发检测通用表情包池中所有图片 URL 的可访问性"""
        pool = self.get_builtin_pool()
        timeout = aiohttp.ClientTimeout(total=8)
        sem = asyncio.Semaphore(6)

        async def _probe(idx: int, item: dict[str, Any], session: aiohttp.ClientSession):
            url = str(item.get("url") or "").strip()
            if not url:
                return {"index": idx, "url": url, "ok": False, "status": 0, "error": "空链接"}
            async with sem:
                try:
                    async with session.head(url, allow_redirects=True) as r:
                        if r.status < 400:
                            return {"index": idx, "url": url, "ok": True, "status": r.status}
                    async with session.get(url, allow_redirects=True) as r2:
                        return {"index": idx, "url": url, "ok": r2.status < 400, "status": r2.status}
                except Exception as e:
                    return {"index": idx, "url": url, "ok": False, "status": 0, "error": str(e)[:80]}

        async with aiohttp.ClientSession(
            timeout=timeout, headers={"User-Agent": "AliceBlog-MemeCheck/1.0"}
        ) as session:
            results = await asyncio.gather(*[_probe(i, it, session) for i, it in enumerate(pool)])
        return list(results)

    async def search_magpie_preview(self, query: str, limit: int = 6) -> dict[str, Any]:
        """供 WebUI 在线联调：尝试检索 meme_magpie 候选列表"""
        magpie = self._get_plugin_instance("astrbot_plugin_meme_magpie")
        if not magpie or not hasattr(magpie, "search_meme_candidates"):
            return {"ok": False, "error": "未检测到 astrbot_plugin_meme_magpie 插件"}
        try:
            candidates = await magpie.search_meme_candidates(None, query, limit=limit)
            items = []
            for c in candidates or []:
                eid = str(c.get("emoji_id") or "")
                cached = self.get_cached_url(eid) if eid else None
                items.append(
                    {
                        "emoji_id": eid,
                        "work": c.get("work", ""),
                        "character": c.get("character", ""),
                        "emotion": c.get("emotion", ""),
                        "scene": c.get("scene", ""),
                        "cached_url": cached["url"] if cached else "",
                    }
                )
            return {"ok": True, "items": items}
        except Exception as e:
            return {"ok": False, "error": f"Magpie 联调检索失败（可能需要真实聊天事件上下文）：{e}"}

    async def pick_meme(
        self,
        event: Any,
        query: str,
        *,
        caption: str = "",
        mode_override: str | None = None,
        character: str = "",
        emotion: str = "",
    ) -> dict[str, Any]:
        mode = (mode_override or self.config.get("meme_mode", "auto")).strip().lower()
        if mode == "disabled":
            return {"ok": False, "error": "表情包配图功能已关闭 (meme_mode=disabled)"}

        if mode in ("auto", "magpie_ferry"):
            res = await self._pick_via_magpie_ferry(
                event, query, caption=caption, character=character, emotion=emotion
            )
            if res.get("ok"):
                return res
            if mode == "magpie_ferry":
                return res
            logger.info(f"[alice_blog] magpie_ferry 未命中/不可用({res.get('error')})，自动回退通用表情池")

        return self._pick_via_builtin_pool(query, caption=caption, emotion=emotion)

    async def _pick_via_magpie_ferry(
        self,
        event: Any,
        query: str,
        *,
        caption: str = "",
        character: str = "",
        emotion: str = "",
    ) -> dict[str, Any]:
        magpie = self._get_plugin_instance("astrbot_plugin_meme_magpie")
        ferry = self._get_plugin_instance("astrbot_plugin_imgbed_ferry")
        if not magpie or not hasattr(magpie, "search_meme_candidates"):
            return {"ok": False, "error": "未检测到 astrbot_plugin_meme_magpie 插件或其公开接口"}
        if not ferry or not hasattr(ferry, "upload_asset"):
            return {"ok": False, "error": "未检测到 astrbot_plugin_imgbed_ferry 插件或其公开接口"}

        filters: dict[str, str] = {}
        if character:
            filters["character"] = character
        if emotion:
            filters["emotion"] = emotion

        try:
            candidates = await magpie.search_meme_candidates(
                event, query, filters=filters or None, limit=8
            )
        except Exception as e:
            return {"ok": False, "error": f"meme_magpie 检索失败: {e}"}

        if not candidates:
            return {"ok": False, "error": f"meme_magpie 未找到匹配「{query}」的表情包"}

        # 智能防复读：优先从 Top 候选中避开最近刚用过的 emoji_id
        fresh = [c for c in candidates if str(c.get("emoji_id") or "") not in self._recent_ids]
        pool_pick = fresh[:3] if fresh else candidates[:3]
        picked = random.choice(pool_pick)
        emoji_id = str(picked.get("emoji_id") or "")
        if not emoji_id:
            return {"ok": False, "error": "meme_magpie 返回的候选缺少 emoji_id"}

        final_caption = (
            caption.strip()
            or str(picked.get("scene") or picked.get("emotion") or query).strip()
        )

        # 命中本地图床映射缓存 -> 0ms 秒出直链，不重复上传图床
        cached = self.get_cached_url(emoji_id)
        if cached and cached.get("url"):
            url = str(cached["url"]).strip()
            self._recent_ids.append(emoji_id)
            self.upsert_cloud_cache(
                emoji_id=emoji_id,
                url=url,
                caption=final_caption,
                work=str(picked.get("work", "")),
                character=str(picked.get("character", "")),
                emotion=str(picked.get("emotion", "")),
            )
            md_url = f"{url}#meme" if "#" not in url else url
            return {
                "ok": True,
                "provider": "magpie_ferry(cached)",
                "url": url,
                "caption": final_caption,
                "markdown": f"![表情:{final_caption}]({md_url})",
                "meta": {
                    "emoji_id": emoji_id,
                    "work": picked.get("work", ""),
                    "character": picked.get("character", ""),
                    "emotion": picked.get("emotion", ""),
                },
            }

        asset = None
        try:
            asset = await magpie.export_meme_asset(emoji_id, event)
            if not asset:
                return {"ok": False, "error": f"导出表情包资源失败 (emoji_id={emoji_id})"}

            folder = str(self.config.get("imgbed_folder") or "alice-blog/memes").strip()
            compress = bool(self.config.get("imgbed_compress", True))
            upload_res = await ferry.upload_asset(
                event,
                asset,
                folder=folder,
                compress=compress,
                output_format="url",
            )
            if not isinstance(upload_res, dict) or not upload_res.get("success"):
                err = (
                    upload_res.get("error")
                    if isinstance(upload_res, dict)
                    else "未知图床上传错误"
                )
                return {"ok": False, "error": f"imgbed_ferry 上传失败: {err}"}

            url = str(upload_res.get("url") or "").strip()
            if not url:
                return {"ok": False, "error": "图床返回了空 URL"}

            self._recent_ids.append(emoji_id)
            self.upsert_cloud_cache(
                emoji_id=emoji_id,
                url=url,
                caption=final_caption,
                work=str(picked.get("work", "")),
                character=str(picked.get("character", "")),
                emotion=str(picked.get("emotion", "")),
            )
            md_url = f"{url}#meme" if "#" not in url else url
            markdown = f"![表情:{final_caption}]({md_url})"
            return {
                "ok": True,
                "provider": "magpie_ferry",
                "url": url,
                "caption": final_caption,
                "markdown": markdown,
                "meta": {
                    "emoji_id": emoji_id,
                    "work": picked.get("work", ""),
                    "character": picked.get("character", ""),
                    "emotion": picked.get("emotion", ""),
                },
            }
        except Exception as e:
            return {"ok": False, "error": f"表情包导出/上传异常: {e}"}
        finally:
            if asset is not None and hasattr(asset, "release"):
                try:
                    asset.release()
                except Exception:
                    pass

    def _pick_via_builtin_pool(
        self, query: str, *, caption: str = "", emotion: str = ""
    ) -> dict[str, Any]:
        pool = self.get_builtin_pool()
        if not pool:
            return {"ok": False, "error": "通用表情包池为空，请在插件 WebUI 中添加表情 URL"}

        tokens = [
            t.lower()
            for t in f"{query} {emotion}".replace("，", " ").replace(",", " ").split()
            if t.strip()
        ]
        scored: list[tuple[int, dict[str, Any]]] = []
        for item in pool:
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            haystack = " ".join([
                str(item.get("name", "")),
                str(item.get("emotion", "")),
                str(item.get("caption", "")),
                " ".join(str(x) for x in (item.get("tags") or [])),
            ]).lower()
            score = 0
            for tok in tokens:
                if tok in haystack:
                    score += 3
                else:
                    for ch in tok:
                        if ch.strip() and ch in haystack:
                            score += 1
            # 近期用过的轻微降权，防复读
            if url in self._recent_ids:
                score -= 2
            scored.append((score, item))

        if not scored:
            return {"ok": False, "error": "通用表情包池中没有有效的 URL"}

        scored.sort(key=lambda x: x[0], reverse=True)
        top_score = scored[0][0]
        top_candidates = [it for sc, it in scored if sc == top_score]
        picked = random.choice(top_candidates)

        url = str(picked["url"]).strip()
        self._recent_ids.append(url)
        final_caption = caption.strip() or str(picked.get("caption") or picked.get("name") or query).strip()
        md_url = f"{url}#meme" if "#" not in url else url
        markdown = f"![表情:{final_caption}]({md_url})"
        return {
            "ok": True,
            "provider": "builtin_pool",
            "url": url,
            "caption": final_caption,
            "markdown": markdown,
            "meta": {"name": picked.get("name", ""), "emotion": picked.get("emotion", "")},
        }
