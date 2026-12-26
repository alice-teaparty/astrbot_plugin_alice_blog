from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp
from astrbot.api import logger

from .meme_match import (
    Intent,
    clean_text,
    content_key,
    description,
    url_key,
    usable_url,
)

try:
    from astrbot.api.star import StarTools
except ImportError:
    StarTools = None

try:
    from astrbot.api.agents import ContextWrapper
except ImportError:
    ContextWrapper = None


PLUGIN_NAME = "astrbot_plugin_alice_blog"


WINDOW = 18
TURN_KEY = "alice_blog_meme_picks"
NO_MATCH = "没有足够贴合且可轮换的图片。换个具体动作或情绪再试，也可以保留纯文字。"


def _turn_keys(event: Any) -> list[str]:
    """Cover and body can be separate tool calls during the same writing turn."""
    try:
        if callable(getattr(event, "get_extra", None)) and callable(
            getattr(event, "set_extra", None)
        ):
            keys = event.get_extra(TURN_KEY)
            if not isinstance(keys, list):
                keys = []
                event.set_extra(TURN_KEY, keys)
            return keys
        keys = getattr(event, TURN_KEY, None)
        if not isinstance(keys, list):
            keys = []
            setattr(event, TURN_KEY, keys)
        return keys
    except (AttributeError, TypeError, ValueError, RuntimeError, KeyError):
        return []  # The SQLite window still works with immutable adapter events.


class DashboardPreview:
    """Read-only public search. No group impersonation, export or upload."""

    unified_msg_origin = "astrbot_plugin_alice_blog:WebUI:preview"

    def get_sender_id(self) -> str:
        return "astrbot_plugin_alice_blog:webui"

    def get_group_id(self) -> str:
        return ""

    def is_admin(self) -> bool:
        return False

    def get_platform_name(self) -> str:
        return "webui"


class MemeService:
    """Search Magpie for public assets, let Ferry handle URL reuse, or use the local pool."""

    def __init__(
        self, context: Any, config: dict[str, Any], data_dir: Path | None = None
    ):
        self.context = context
        self.config = config
        self._pick_lock = asyncio.Lock()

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
                CREATE TABLE IF NOT EXISTS meme_recent (
                    seq INTEGER PRIMARY KEY,
                    image TEXT NOT NULL,
                    link TEXT NOT NULL,
                    used REAL NOT NULL
                );
                """
            )

    def _get_plugin_instance(self, plugin_name: str) -> Any | None:
        try:
            meta = self.context.get_registered_star(plugin_name)
            if not meta or getattr(meta, "activated", True) is False:
                return None
            return getattr(meta, "star_cls", None) or getattr(meta, "star", None)
        except (LookupError, AttributeError, RuntimeError, TypeError, ValueError) as e:
            logger.debug(
                f"[alice_blog] 获取插件 {plugin_name} 失败: {type(e).__name__}"
            )
            return None

    def _magpie(self) -> Any | None:
        """Prefer the documented integration facade. Older builds expose methods directly."""
        plugin = self._get_plugin_instance("astrbot_plugin_meme_magpie")
        api = getattr(plugin, "get_meme_integration_api", None)
        if callable(api):
            try:
                return api()
            except Exception as exc:  # noqa: BLE001 - hot reload can invalidate a provider
                logger.debug(f"[alice_blog] 神偷接口暂不可用：{type(exc).__name__}")
                return None
        return plugin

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
        """Legacy emoji_N rows are ambiguous. Keep them out of all pickers."""
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT emoji_id,url,caption,work,character,emotion,use_count,last_used_at
                FROM meme_usage_cache WHERE emoji_id LIKE 'sha256:%'
                ORDER BY last_used_ts DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows if usable_url(r["url"])]

    def _history(self) -> dict[str, int]:
        """Distance from the last successful pick, shared across both providers."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT image,link,used FROM meme_recent ORDER BY seq DESC LIMIT ?",
                (WINDOW,),
            ).fetchall()
        recent = {}
        for distance, row in enumerate(rows):
            if time.time() - row["used"] > 7 * 86400:
                continue
            # A lone good match can be reused the next day, never twice in a row
            # in the same writing session.
            age = max(1, distance) if time.time() - row["used"] > 86400 else distance
            for key in (row["image"], row["link"]):
                if key:
                    recent.setdefault(key, age)
        return recent

    def _remember(self, key: str, item: dict, url: str) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO meme_recent(image,link,used) VALUES (?,?,?)",
                (key, url_key(url), now),
            )
            conn.execute(
                "DELETE FROM meme_recent WHERE seq NOT IN (SELECT seq FROM meme_recent ORDER BY seq DESC LIMIT ?)",
                (WINDOW,),
            )
            if not key.startswith("sha256:"):
                return
            # This table is an audit of confirmed uploads, never authority to
            # serve a cached image. Permissions and reuse belong to the providers.
            conn.execute(
                """INSERT INTO meme_usage_cache
                (emoji_id,url,caption,work,character,emotion,use_count,last_used_ts,last_used_at)
                VALUES(?,?,?,?,?,?,1,?,?) ON CONFLICT(emoji_id) DO UPDATE SET
                url=excluded.url, caption=excluded.caption, work=excluded.work,
                character=excluded.character, emotion=excluded.emotion,
                use_count=meme_usage_cache.use_count+1, last_used_ts=excluded.last_used_ts,
                last_used_at=excluded.last_used_at""",
                (
                    key,
                    url,
                    description(item),
                    clean_text(item.get("work")),
                    clean_text(item.get("character")),
                    clean_text(item.get("emotion") or item.get("category")),
                    now,
                    datetime.fromtimestamp(now, timezone.utc)
                    .astimezone()
                    .strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )

    def delete_cloud_cache(self, emoji_id: str = "") -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM meme_usage_cache WHERE emoji_id LIKE 'sha256:%' AND (?='' OR emoji_id=?)",
                (emoji_id, emoji_id),
            )
            return cur.rowcount or 0

    def get_status(self) -> dict[str, Any]:
        magpie = self._magpie()
        ferry = self._get_plugin_instance("astrbot_plugin_imgbed_ferry")
        with self._connect() as conn:
            total, verified = conn.execute(
                "SELECT COUNT(*), COUNT(CASE WHEN emoji_id LIKE 'sha256:%' THEN 1 END) FROM meme_usage_cache"
            ).fetchone()
            recent = conn.execute(
                "SELECT COUNT(*) FROM meme_recent WHERE used>=?",
                (time.time() - 7 * 86400,),
            ).fetchone()[0]
        return {
            "mode": self.config.get("meme_mode", "auto"),
            "magpie_available": all(
                callable(getattr(magpie, name, None))
                for name in ("search_meme_candidates", "export_meme_asset")
            ),
            "ferry_available": callable(getattr(ferry, "upload_asset", None)),
            "builtin_pool_count": len(self.get_builtin_pool()),
            "cloud_cache_count": verified,
            "legacy_cache_count": total - verified,
            "recent_count": recent,
            "window": WINDOW,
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

    @staticmethod
    def _rank(
        items: list,
        intent: Intent,
        history: dict[str, int],
        *,
        external: bool,
        preview: bool = False,
    ) -> list[tuple[str, dict]]:
        pool = {}
        for rank, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            if external:
                if item.get("scope_mode") != "public" or not item.get("emoji_id"):
                    continue
                key = content_key(item.get("hash"))
                if not key:
                    continue
            else:
                url = usable_url(item.get("url"))
                if not url:
                    continue
                key = url_key(url)
            if key in pool or (not preview and history.get(key) == 0):
                continue
            score = intent.score(item)
            if score:
                # Respect Magpie's ordering within a relevance band. Break ties
                # with its real use count, then rotate the little-used images.
                uses = item.get("use_count", 0)
                penalty = min(1.5, max(0, uses) * 0.05) if isinstance(uses, int) else 0
                pool[key] = (
                    item,
                    score,
                    score - min(rank, 20) * 0.07 - penalty + random.random() * 0.75,
                )
        if not pool:
            return []
        best = max(score for _, score, _ in pool.values())
        eligible = [key for key, (_, score, _) in pool.items() if score >= best * 0.6]
        eligible.sort(
            key=lambda k: (history.get(k, WINDOW + 1), pool[k][2]), reverse=True
        )
        return [(key, pool[key][0]) for key in eligible]

    async def _candidates(
        self,
        magpie: Any,
        event: Any,
        intent: Intent,
        history: dict[str, int],
        *,
        preview: bool = False,
    ):
        filters = {"scope": "public"}
        if intent.character:
            filters["character"] = intent.character

        async def search(phrase: str) -> list[tuple[str, dict]]:
            rows = await asyncio.wait_for(
                magpie.search_meme_candidates(event, phrase, limit=24, filters=filters),
                timeout=8,
            )
            return self._rank(
                list(rows or [])[:24], intent, history, external=True, preview=preview
            )

        # Each search overwrites the event's IDs. Remember only the query for a
        # fallback and spend the last search refreshing its slots if necessary.
        fallback, previous_age = "", -1
        ranked = []
        for index, phrase in enumerate(intent.searches()):
            if index == 2 and fallback:
                return await search(fallback)
            ranked = await search(phrase)
            if not ranked:
                continue
            if preview or ranked[0][0] not in history or index == 2:
                return ranked
            if fallback:
                return (
                    ranked
                    if history[ranked[0][0]] >= previous_age
                    else await search(fallback)
                )
            fallback, previous_age = phrase, history[ranked[0][0]]
        if not fallback:
            return []
        return ranked if ranked else await search(fallback)

    async def search_magpie_preview(
        self, query: str, limit: int = 6, *, emotion: str = "", character: str = ""
    ) -> dict[str, Any]:
        magpie = self._magpie()
        if not callable(getattr(magpie, "search_meme_candidates", None)):
            return {"ok": False, "error": "未检测到 meme神偷。"}
        try:
            history = await asyncio.to_thread(self._history)
            ranked = await self._candidates(
                magpie,
                DashboardPreview(),
                Intent(query, emotion, character),
                history,
                preview=True,
            )
        except Exception as exc:  # noqa: BLE001 - integration boundary
            logger.info(f"[alice_blog] 预览神偷候选失败：{type(exc).__name__}")
            return {
                "ok": False,
                "error": "神偷预览暂不可用，请检查插件的检索与会话设置。",
            }
        return {
            "ok": True,
            "items": [
                {
                    "character": clean_text(c.get("character")),
                    "work": clean_text(c.get("work")),
                    "emotion": clean_text(c.get("emotion") or c.get("category")),
                    "scene": description(c),
                    "overlay": clean_text(c.get("overlay_text"), 60),
                    "recent": key in history,
                }
                for key, c in ranked[:limit]
            ],
        }

    @staticmethod
    def _result(intent: Intent, item: dict, url: str, provider: str) -> dict[str, Any]:
        label = intent.label(item)
        md_url = url.replace("(", "%28").replace(")", "%29") + "#meme"
        return {
            "ok": True,
            "provider": provider,
            "url": url,
            "caption": label,
            "markdown": f"![表情:{label}]({md_url})",
            "meta": {
                "name": clean_text(item.get("name")),
                "character": clean_text(item.get("character")),
                "emotion": clean_text(item.get("emotion") or item.get("category")),
                "scene": description(item),
                "overlay": clean_text(item.get("overlay_text"), 60),
                "work": clean_text(item.get("work")),
            },
        }

    def _builtin(
        self, intent: Intent, history: dict[str, int], *, preview: bool = False
    ) -> dict[str, Any]:
        ranked = self._rank(
            self.get_builtin_pool(), intent, history, external=False, preview=preview
        )
        if not ranked:
            return {"ok": False, "error": NO_MATCH}
        key, item = ranked[0]
        url = usable_url(item["url"])
        if not preview:
            self._remember(key, item, url)
        result = self._result(intent, item, url, "builtin_pool")
        result["recent"] = key in history
        return result

    def preview_builtin(
        self, query: str, *, caption: str = "", emotion: str = "", character: str = ""
    ) -> dict[str, Any]:
        return self._builtin(
            Intent(query, emotion, character, caption), self._history(), preview=True
        )

    async def _external(
        self, event: Any, intent: Intent, history: dict[str, int]
    ) -> dict[str, Any]:
        magpie = self._magpie()
        ferry = self._get_plugin_instance("astrbot_plugin_imgbed_ferry")
        if (
            not magpie
            or not callable(getattr(magpie, "export_meme_asset", None))
            or not callable(getattr(magpie, "search_meme_candidates", None))
        ):
            return {"ok": False, "error": "meme神偷的搜索或导出接口不可用。"}
        if not callable(getattr(ferry, "upload_asset", None)):
            return {"ok": False, "error": "图床摆渡的上传接口不可用。"}
        ranked = await self._candidates(magpie, event, intent, history)
        if not ranked:
            return {"ok": False, "error": NO_MATCH}
        for key, item in ranked[:3]:
            asset = None
            try:
                try:
                    asset = await asyncio.wait_for(
                        magpie.export_meme_asset(item["emoji_id"], event), timeout=5
                    )
                except Exception as exc:  # noqa: BLE001 - an expired candidate need not block the next one
                    logger.debug(f"[alice_blog] 表情候选导出失败：{type(exc).__name__}")
                    continue
                if not asset or content_key(getattr(asset, "sha256", None)) != key:
                    continue
                metadata = getattr(asset, "metadata", None)
                if (
                    not isinstance(metadata, dict)
                    or metadata.get("scope_mode") != "public"
                ):
                    continue
                if metadata.get("hash") and content_key(metadata["hash"]) != key:
                    continue
                actual = {**item, **metadata}
                if not intent.score(actual):
                    continue
                # Always use Ferry, even for a familiar SHA. Only Ferry knows the
                # current endpoint, compression policy, permissions and quota.
                result = await asyncio.wait_for(
                    ferry.upload_asset(
                        event,
                        asset,
                        folder=str(
                            self.config.get("imgbed_folder") or "alice-blog/memes"
                        ).strip(),
                        compress=bool(self.config.get("imgbed_compress", True)),
                        output_format="url",
                    ),
                    timeout=28,
                )
                if (
                    not isinstance(result, dict)
                    or not result.get("success")
                    or not (url := usable_url(result.get("url")))
                ):
                    return {
                        "ok": False,
                        "error": "图床未返回有效图片链接，请检查上传权限和配额。",
                    }
                if history.get(url_key(url)) == 0:
                    continue
                await asyncio.to_thread(self._remember, key, actual, url)
                selected = self._result(
                    intent,
                    actual,
                    url,
                    "magpie_ferry(reused)" if result.get("reused") else "magpie_ferry",
                )
                selected["_image_key"] = key
                return selected
            finally:
                if callable(getattr(asset, "release", None)):
                    try:
                        asset.release()
                    except Exception as exc:  # noqa: BLE001 - do not mask a completed upload
                        logger.debug(
                            f"[alice_blog] 表情资源释放失败：{type(exc).__name__}"
                        )
        return {
            "ok": False,
            "error": "没有可核验且未刚刚使用的公开候选。可换一个动作，或保留纯文字。",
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
        mode = (
            str(mode_override or self.config.get("meme_mode", "auto")).strip().lower()
        )
        if mode not in ("auto", "magpie_ferry", "builtin_pool"):
            return {"ok": False, "error": "表情包配图功能已关闭。"}
        intent = Intent(query, emotion, character, caption)
        if not intent.searches():
            return {"ok": False, "error": "请提供一个具体的表情或情绪。"}
        # Keep selection, short-lived candidate export and history updates in
        # order, including concurrent tool calls on the same AstrBot event.
        async with self._pick_lock:
            if ContextWrapper is not None and isinstance(event, ContextWrapper):
                event = event.context.event
            turn = _turn_keys(event)
            history = await asyncio.to_thread(self._history)
            history.update(dict.fromkeys(turn, 0))
            if mode != "builtin_pool":
                try:
                    external = await asyncio.wait_for(
                        self._external(event, intent, history), timeout=42
                    )
                except Exception as exc:  # noqa: BLE001 - isolate external provider failures
                    logger.warning(f"[alice_blog] 表情联动失败：{type(exc).__name__}")
                    external = {"ok": False, "error": "表情联动超时或暂时不可用。"}
                if external["ok"] or mode == "magpie_ferry":
                    if external["ok"]:
                        turn.extend(
                            (external.pop("_image_key"), url_key(external["url"]))
                        )
                    return external
            builtin = await asyncio.to_thread(self._builtin, intent, history)
            if builtin["ok"]:
                turn.append(url_key(builtin["url"]))
            if (
                mode == "auto"
                and not builtin["ok"]
                and external.get("error") != NO_MATCH
            ):
                return {
                    "ok": False,
                    "error": external["error"] + " 通用池也无合适配图，请保留纯文字。",
                }
            return builtin
