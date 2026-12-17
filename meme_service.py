from __future__ import annotations

import json
import random
from typing import Any

from astrbot.api import logger


class MemeService:
    """
    双模式博客表情包服务：
    1. magpie_ferry: 联动 astrbot_plugin_meme_magpie 检索与导出表情包 + astrbot_plugin_imgbed_ferry 上传图床
    2. builtin_pool: 通用内置/自定义情绪标签表情包池（零外部插件依赖，支持 WebUI 可视化增删）
    3. auto: 优先 magpie_ferry，不可用或无命中时自动平滑降级到 builtin_pool
    """

    def __init__(self, context: Any, config: dict[str, Any]):
        self.context = context
        self.config = config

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

    def get_status(self) -> dict[str, Any]:
        magpie = self._get_plugin_instance("astrbot_plugin_meme_magpie")
        ferry = self._get_plugin_instance("astrbot_plugin_imgbed_ferry")
        pool = self.get_builtin_pool()
        return {
            "mode": self.config.get("meme_mode", "auto"),
            "magpie_available": bool(
                magpie
                and hasattr(magpie, "search_meme_candidates")
                and hasattr(magpie, "export_meme_asset")
            ),
            "ferry_available": bool(ferry and hasattr(ferry, "upload_asset")),
            "builtin_pool_count": len(pool),
            "imgbed_folder": self.config.get("imgbed_folder", "alice-blog/memes"),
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
                event, query, filters=filters or None, limit=5
            )
        except Exception as e:
            return {"ok": False, "error": f"meme_magpie 检索失败: {e}"}

        if not candidates:
            return {"ok": False, "error": f"meme_magpie 未找到匹配「{query}」的表情包"}

        picked = candidates[0]
        emoji_id = picked.get("emoji_id")
        if not emoji_id:
            return {"ok": False, "error": "meme_magpie 返回的候选缺少 emoji_id"}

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

            final_caption = (
                caption.strip()
                or str(picked.get("scene") or picked.get("emotion") or query).strip()
            )
            # 带 #meme 锚点，博客渲染器自动以轻巧贴纸卡片样式渲染并带图注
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

        tokens = [t.lower() for t in f"{query} {emotion}".replace("，", " ").replace(",", " ").split() if t.strip()]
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
                    # 中文单字/双字部分匹配兜底
                    for ch in tok:
                        if ch.strip() and ch in haystack:
                            score += 1
            scored.append((score, item))

        if not scored:
            return {"ok": False, "error": "通用表情包池中没有有效的 URL"}

        scored.sort(key=lambda x: x[0], reverse=True)
        top_score = scored[0][0]
        top_candidates = [it for sc, it in scored if sc == top_score]
        picked = random.choice(top_candidates)

        url = str(picked["url"]).strip()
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
