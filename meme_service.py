from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import time
from collections import deque
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ClassVar

import aiohttp
from astrbot.api import logger

try:
    from astrbot.api.star import StarTools
except ImportError:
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
       - SQLite Magpie 图床直链映射缓存（命中时复用已上传链接，统计使用次数与热门榜）
       - 批量坏链检测 & 群图一键收编进通用池
    """

    def __init__(
        self, context: Any, config: dict[str, Any], data_dir: Path | None = None
    ):
        self.context = context
        self.config = config
        self._recent_ids: deque[str] = deque(maxlen=18)

        if data_dir is None:
            if StarTools is not None:
                try:
                    data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))
                except (AttributeError, RuntimeError, OSError, ValueError):
                    data_dir = Path("data/plugin_data") / PLUGIN_NAME
            else:
                data_dir = Path("data/plugin_data") / PLUGIN_NAME
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "meme_cache.db"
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
        except (LookupError, AttributeError, RuntimeError, TypeError, ValueError) as e:
            logger.debug(
                f"[alice_blog] 获取插件 {plugin_name} 失败: {type(e).__name__}"
            )
            return None

    def get_builtin_pool(self) -> list[dict[str, Any]]:
        raw = self.config.get("builtin_meme_pool", "[]")
        if isinstance(raw, list):
            return raw
        try:
            parsed = json.loads(str(raw or "[]"))
            return parsed if isinstance(parsed, list) else []
        except (ValueError, TypeError):
            return []

    def save_builtin_pool(self, items: list[dict[str, Any]]) -> None:
        self.config["builtin_meme_pool"] = json.dumps(
            items, ensure_ascii=False, indent=2
        )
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
        now_str = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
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
                (
                    str(emoji_id),
                    url,
                    caption,
                    work,
                    character,
                    emotion,
                    now_ts,
                    now_str,
                ),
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
            cache_cnt = conn.execute(
                "SELECT COUNT(*) FROM meme_usage_cache"
            ).fetchone()[0]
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

        async def _probe(
            idx: int, item: dict[str, Any], session: aiohttp.ClientSession
        ):
            url = str(item.get("url") or "").strip()
            if not url:
                return {
                    "index": idx,
                    "url": url,
                    "ok": False,
                    "status": 0,
                    "error": "空链接",
                }
            async with sem:
                try:
                    async with session.head(url, allow_redirects=True) as r:
                        if r.status < 400:
                            return {
                                "index": idx,
                                "url": url,
                                "ok": True,
                                "status": r.status,
                            }
                    async with session.get(url, allow_redirects=True) as r2:
                        return {
                            "index": idx,
                            "url": url,
                            "ok": r2.status < 400,
                            "status": r2.status,
                        }
                except (aiohttp.ClientError, OSError, ValueError) as e:
                    return {
                        "index": idx,
                        "url": url,
                        "ok": False,
                        "status": 0,
                        "error": type(e).__name__,
                    }

        async with aiohttp.ClientSession(
            timeout=timeout, headers={"User-Agent": "AliceBlog-MemeCheck/1.0"}
        ) as session:
            results = await asyncio.gather(
                *[_probe(i, it, session) for i, it in enumerate(pool)]
            )
        return list(results)

    async def search_magpie_preview(self, query: str, limit: int = 6) -> dict[str, Any]:
        """供 WebUI 在线联调：尝试检索 meme_magpie 候选列表"""
        magpie = self._get_plugin_instance("astrbot_plugin_meme_magpie")
        if not magpie or not hasattr(magpie, "search_meme_candidates"):
            return {"ok": False, "error": "未检测到 astrbot_plugin_meme_magpie 插件"}
        try:
            try:
                candidates = await asyncio.wait_for(
                    magpie.search_meme_candidates(None, query, limit=limit), timeout=12
                )
            except Exception as exc:  # noqa: BLE001 - external search may require a chat event
                logger.debug(f"[alice_blog] 表情预览失败：{type(exc).__name__}")
                return {
                    "ok": False,
                    "error": "外部表情检索暂时不可用，请检查联动插件。",
                }
            items = []
            for c in candidates or []:
                eid = str(c.get("emoji_id") or "")
                cached = (
                    await asyncio.to_thread(self.get_cached_url, eid) if eid else None
                )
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
        except (
            LookupError,
            AttributeError,
            TypeError,
            ValueError,
            OSError,
            RuntimeError,
            sqlite3.Error,
        ) as e:
            return {
                "ok": False,
                "error": f"Magpie 联调检索失败（可能需要真实聊天事件上下文）：{type(e).__name__}",
            }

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
            logger.info(
                f"[alice_blog] magpie_ferry 未命中/不可用({res.get('error')})，自动回退通用表情池"
            )

        return self._pick_via_builtin_pool(query, caption=caption, emotion=emotion)

    _EMOTION_TO_MAGPIE: ClassVar[dict[str, list[str]]] = {
        "开心": ["happy", "excitement"],
        "兴奋": ["excitement", "happy"],
        "高兴": ["happy", "excitement"],
        "得意": ["happy", "troll"],
        "难过": ["sad", "cry"],
        "委屈": ["sad", "cry", "shy"],
        "崩溃": ["cry", "sad", "sigh"],
        "哭": ["cry", "sad"],
        "生气": ["angry", "disgust"],
        "愤怒": ["angry"],
        "吐槽": ["troll", "sigh", "disgust"],
        "无语": ["sigh", "dumb", "troll", "confused"],
        "无奈": ["sigh", "tired", "confused"],
        "汗颜": ["embarrassed", "sigh"],
        "尴尬": ["embarrassed", "shy"],
        "害羞": ["shy", "embarrassed", "love"],
        "震惊": ["surprised", "fear"],
        "惊讶": ["surprised"],
        "离谱": ["surprised", "dumb", "troll"],
        "疑问": ["confused", "think"],
        "困惑": ["confused", "think"],
        "思考": ["think", "confused"],
        "发呆": ["dumb", "think", "SLEEP"],
        "困": ["SLEEP", "tired"],
        "累": ["tired", "SLEEP", "sigh"],
        "喜爱": ["love", "happy", "excitement"],
        "喜欢": ["love", "happy"],
        "期待": ["excitement", "love", "happy"],
        "感谢": ["thank", "love", "happy"],
        "谢谢": ["thank", "happy"],
        "害怕": ["fear", "surprised"],
        "嫌弃": ["disgust", "angry"],
        "摆烂": ["tired", "SLEEP", "sigh"],
        "吃瓜": ["troll", "happy", "surprised"],
        "打招呼": ["happy", "love"],
        "美味": ["happy", "love", "excitement"],
        "好吃": ["happy", "love", "excitement"],
    }

    def _map_emotion_to_magpie_categories(
        self, query: str, emotion: str = ""
    ) -> list[str]:
        text = f"{emotion} {query}".strip()
        cats: list[str] = []
        for zh, en_list in self._EMOTION_TO_MAGPIE.items():
            if zh in text:
                for c in en_list:
                    if c not in cats:
                        cats.append(c)
        return cats

    async def _search_magpie_with_fallback(
        self,
        magpie: Any,
        event: Any,
        query: str,
        *,
        character: str = "",
        emotion: str = "",
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """多级语义回退检索，最大化利用 meme_magpie 的数百张表情包，尽量不出现未命中。"""
        base_filters: dict[str, str] = {}
        if character:
            base_filters["character"] = character

        # 构造多级检索计划：(search_query, filters)
        plan: list[tuple[str, dict[str, str] | None]] = []

        # 1. 原始查询（不把中文 emotion 塞进英文过滤字段，避免 0 命中；仅保留 character 过滤）
        clean_query = str(query or "").strip()
        if clean_query:
            plan.append((clean_query, base_filters or None))
            if base_filters:
                plan.append((clean_query, None))

        # 2. 拆词逐个检索（优先较长词和核心情绪词）
        tokens = [
            t.strip()
            for t in f"{emotion} {clean_query}".replace("，", " ")
            .replace(",", " ")
            .replace("/", " ")
            .split()
            if t.strip()
        ]
        seen_q: set[str] = {clean_query}
        for tok in tokens:
            if tok not in seen_q:
                seen_q.add(tok)
                plan.append((tok, None))

        # 3. 映射到 Magpie 英文情绪分类名检索（happy/sigh/troll/confused/surprised 等）
        for cat in self._map_emotion_to_magpie_categories(clean_query, emotion):
            if cat not in seen_q:
                seen_q.add(cat)
                plan.append((cat, None))

        # 4. 终极兜底：随机抽一个常见通用分类词，保证 Magpie 库能被充分利用
        fallback_cats = [
            "happy",
            "sigh",
            "troll",
            "confused",
            "surprised",
            "think",
            "love",
        ]
        random.shuffle(fallback_cats)
        for cat in fallback_cats[:2]:
            if cat not in seen_q:
                seen_q.add(cat)
                plan.append((cat, None))

        for q_try, flt in plan:
            try:
                res = await magpie.search_meme_candidates(
                    event, q_try, filters=flt, limit=limit
                )
                if res:
                    if q_try != clean_query:
                        logger.info(
                            f"[alice_blog] meme_magpie 多级回退命中: 原词「{clean_query}」→ 命中词「{q_try}」({len(res)}条)"
                        )
                    return list(res)
            except Exception as e:  # noqa: BLE001 - external search provider may reject a query
                logger.debug(f"[alice_blog] meme_magpie 检索异常: {type(e).__name__}")
        return []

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
            return {
                "ok": False,
                "error": "未检测到 astrbot_plugin_meme_magpie 插件或其公开接口",
            }
        if not ferry or not hasattr(ferry, "upload_asset"):
            return {
                "ok": False,
                "error": "未检测到 astrbot_plugin_imgbed_ferry 插件或其公开接口",
            }

        candidates = await self._search_magpie_with_fallback(
            magpie,
            event,
            query,
            character=character,
            emotion=emotion,
            limit=8,
        )

        if not candidates:
            return {"ok": False, "error": f"meme_magpie 未找到匹配「{query}」的表情包"}

        # 智能防复读：优先从 Top 候选中避开最近刚用过的 emoji_id
        fresh = [
            c
            for c in candidates
            if str(c.get("emoji_id") or "") not in self._recent_ids
        ]
        pool_pick = fresh[:3] if fresh else candidates[:3]
        picked = random.choice(pool_pick)
        emoji_id = str(picked.get("emoji_id") or "")
        if not emoji_id:
            return {"ok": False, "error": "meme_magpie 返回的候选缺少 emoji_id"}

        final_caption = (
            caption.strip()
            or str(picked.get("scene") or picked.get("emotion") or query).strip()
        )

        # 命中缓存时复用已有直链，避免重复上传
        cached = await asyncio.to_thread(self.get_cached_url, emoji_id)
        if cached and cached.get("url"):
            url = str(cached["url"]).strip()
            self._recent_ids.append(emoji_id)
            await asyncio.to_thread(
                self.upsert_cloud_cache,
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
                return {
                    "ok": False,
                    "error": f"导出表情包资源失败 (emoji_id={emoji_id})",
                }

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
                return {
                    "ok": False,
                    "error": "图床未确认上传，请检查 imgbed_ferry 的配置。",
                }

            url = str(upload_res.get("url") or "").strip()
            if not url:
                return {"ok": False, "error": "图床返回了空 URL"}

            self._recent_ids.append(emoji_id)
            await asyncio.to_thread(
                self.upsert_cloud_cache,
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
        except Exception as e:  # noqa: BLE001 - fall back on third-party export or upload errors
            return {"ok": False, "error": f"表情包导出/上传异常: {type(e).__name__}"}
        finally:
            if asset is not None and hasattr(asset, "release"):
                try:
                    asset.release()
                except Exception as exc:  # noqa: BLE001 - external cleanup must not mask the upload result
                    logger.debug(
                        f"[alice_blog] 表情临时文件释放失败：{type(exc).__name__}"
                    )

    def _pick_via_builtin_pool(
        self, query: str, *, caption: str = "", emotion: str = ""
    ) -> dict[str, Any]:
        pool = self.get_builtin_pool()
        if not pool:
            return {
                "ok": False,
                "error": "通用表情包池为空，请在插件 WebUI 中添加表情 URL",
            }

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
            haystack = " ".join(
                [
                    str(item.get("name", "")),
                    str(item.get("emotion", "")),
                    str(item.get("caption", "")),
                    " ".join(str(x) for x in (item.get("tags") or [])),
                ]
            ).lower()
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
        final_caption = (
            caption.strip()
            or str(picked.get("caption") or picked.get("name") or query).strip()
        )
        md_url = f"{url}#meme" if "#" not in url else url
        markdown = f"![表情:{final_caption}]({md_url})"
        return {
            "ok": True,
            "provider": "builtin_pool",
            "url": url,
            "caption": final_caption,
            "markdown": markdown,
            "meta": {
                "name": picked.get("name", ""),
                "emotion": picked.get("emotion", ""),
            },
        }
