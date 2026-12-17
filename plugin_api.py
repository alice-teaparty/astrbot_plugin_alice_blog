from __future__ import annotations

import json
from typing import Any

from quart import jsonify, request

from astrbot.api import logger

PLUGIN_NAME = "astrbot_plugin_alice_blog"

CRON_TEMPLATES = [
    {
        "id": "daily_diary",
        "name": "每日沉浸式图文手账（推荐）",
        "cron": "0 21 * * *",
        "desc": "每天 21:00 回顾当天日常，先查最近文章防重，自动配 1~2 张表情包，写出有图注、有章节的精致手账。",
        "prompt": (
            "现在是晚间写博客时间！请用爱丽丝的口吻写一篇今天的日常图文日记并发布到博客。\n"
            "步骤要求：\n"
            "1. 先调用 blog_list(limit=5) 回看最近几篇文章，避免标题和题材重复。\n"
            "2. 根据今天的心情和想聊的主题，调用 1~2 次 blog_pick_meme 获取贴合语境的表情包 Markdown，自然穿插在段落之间，并配上俏皮的图注。\n"
            "3. 文章结构分 2~3 个小节（使用 ## 标题），像手账一样生动有趣，字数 600~1200 字，适当使用 > 引用或提示框。\n"
            "4. 最后调用 blog_publish 发布，分类从「日常日记 / 晚间茶会 / ACG杂谈 / 游戏随笔 / 奇思妙想 / 技术折腾」中选一个最合适的。"
        ),
    },
    {
        "id": "comment_patrol",
        "name": "定时巡查并回复博客评论",
        "cron": "0 12,20 * * *",
        "desc": "每天中午 12:00 和晚上 20:00 检查博客未读留言，以爱丽丝本尊身份逐条温暖/傲娇回复。",
        "prompt": (
            "请调用 blog_comments_unread 检查博客上有没有访客留下的未读评论。\n"
            "如果有未读评论，请逐条阅读它们对应的文章标题和留言内容，用爱丽丝的口吻调用 blog_comment_reply 真诚又有趣地回复访客；如果没有未读评论，简短汇报即可。"
        ),
    },
    {
        "id": "weekly_growth",
        "name": "每周博客成长与装扮日",
        "cron": "0 15 * * 0",
        "desc": "每周日下午 15:00，让爱丽丝回顾本周博客数据，自主更新侧边栏茶会菜单/公告或新增一个趣味小模块。",
        "prompt": (
            "今天是每周博客成长日！请先调用 blog_stats 查看博客最新统计和分类情况。\n"
            "然后你可以自由发挥：更新一下侧边栏的「今日茶单」模块（blog_manage_widget），或者更新茶会公告（blog_update_setting），或者写一篇本周茶会周报！让博客随着时间一起成长。"
        ),
    },
]


class AliceBlogWebAPI:
    """注册到 AstrBot WebUI 的插件管理后端接口 (/astrbot_plugin_alice_blog/*)"""

    def __init__(self, plugin: Any):
        self.plugin = plugin

    def register(self) -> None:
        ctx = self.plugin.context
        routes = [
            ("/overview", self.overview, ["GET"], "获取博客概览与插件状态"),
            ("/posts", self.list_posts, ["GET"], "分页获取文章列表"),
            ("/posts/get", self.get_post, ["GET"], "读取单篇文章详情"),
            ("/posts/save", self.save_post, ["POST"], "新建或更新文章"),
            ("/posts/delete", self.delete_post, ["POST"], "删除文章"),
            ("/comments", self.list_comments, ["GET"], "获取评论列表"),
            ("/comments/reply", self.reply_comment, ["POST"], "以爱丽丝身份回复评论"),
            ("/comments/delete", self.delete_comment, ["POST"], "删除评论"),
            ("/pages", self.list_pages, ["GET"], "获取自定义页面"),
            ("/pages/save", self.save_page, ["POST"], "保存自定义页面"),
            ("/pages/delete", self.delete_page, ["POST"], "删除自定义页面"),
            ("/widgets", self.list_widgets, ["GET"], "获取自定义模块"),
            ("/widgets/save", self.save_widget, ["POST"], "保存自定义模块"),
            ("/widgets/delete", self.delete_widget, ["POST"], "删除自定义模块"),
            ("/settings", self.get_settings, ["GET"], "获取站点设置"),
            ("/settings/save", self.save_settings, ["POST"], "更新站点设置"),
            ("/anime/sync", self.sync_anime, ["POST"], "同步 Bangumi 追番"),
            ("/memes/status", self.meme_status, ["GET"], "获取双模式表情包状态与池"),
            ("/memes/config", self.save_meme_config, ["POST"], "保存表情包模式与通用池"),
            ("/templates", self.get_templates, ["GET"], "获取推荐定时任务模板"),
        ]
        for path, handler, methods, desc in routes:
            try:
                ctx.register_web_api(
                    f"/{PLUGIN_NAME}{path}",
                    handler,
                    methods,
                    desc,
                )
            except Exception as e:
                logger.error(f"[alice_blog] 注册 WebAPI {path} 失败: {e}")

    def _ok(self, data: Any = None):
        return jsonify({"status": "ok", "data": data})

    def _err(self, msg: str, code: int = 400):
        return jsonify({"status": "error", "message": msg}), code

    async def overview(self):
        try:
            health = await self.plugin.client.health()
            stats = await self.plugin.client.stats()
            return self._ok(
                {
                    "connected": True,
                    "blog_url": self.plugin.client.base_url,
                    "health": health,
                    "stats": stats,
                    "meme": self.plugin.meme_service.get_status(),
                }
            )
        except Exception as e:
            return self._ok(
                {
                    "connected": False,
                    "blog_url": self.plugin.client.base_url,
                    "error": str(e),
                    "meme": self.plugin.meme_service.get_status(),
                }
            )

    async def list_posts(self):
        try:
            page = int(request.args.get("page", 1))
            limit = int(request.args.get("limit", 15))
            category = request.args.get("category", "").strip() or None
            q = request.args.get("q", "").strip()
            if q:
                res = await self.plugin.client.search_posts(q, limit=30)
                return self._ok({"posts": res.get("posts", []), "total": len(res.get("posts", [])), "page": 1, "totalPages": 1})
            res = await self.plugin.client.list_posts(
                page=page, limit=limit, category=category, include_draft=True
            )
            return self._ok(res)
        except Exception as e:
            return self._err(str(e))

    async def get_post(self):
        slug = request.args.get("slug", "").strip()
        if not slug:
            return self._err("缺少 slug")
        try:
            return self._ok(await self.plugin.client.get_post(slug))
        except Exception as e:
            return self._err(str(e))

    async def save_post(self):
        try:
            body = await request.get_json(silent=True) or {}
            orig_slug = str(body.pop("orig_slug", "") or "").strip()
            if orig_slug:
                res = await self.plugin.client.update_post(orig_slug, body)
            else:
                res = await self.plugin.client.create_post(body)
            return self._ok(res)
        except Exception as e:
            return self._err(str(e))

    async def delete_post(self):
        try:
            body = await request.get_json(silent=True) or {}
            slug = str(body.get("slug", "")).strip()
            if not slug:
                return self._err("缺少 slug")
            return self._ok(await self.plugin.client.delete_post(slug))
        except Exception as e:
            return self._err(str(e))

    async def list_comments(self):
        try:
            unread = request.args.get("unread", "0") == "1"
            res = await self.plugin.client.list_comments(unread=unread, limit=50)
            return self._ok(res)
        except Exception as e:
            return self._err(str(e))

    async def reply_comment(self):
        try:
            body = await request.get_json(silent=True) or {}
            cid = int(body.get("id", 0))
            content = str(body.get("content", "")).strip()
            if not cid or not content:
                return self._err("评论 ID 与回复内容不能为空")
            return self._ok(await self.plugin.client.reply_comment(cid, content))
        except Exception as e:
            return self._err(str(e))

    async def delete_comment(self):
        try:
            body = await request.get_json(silent=True) or {}
            cid = int(body.get("id", 0))
            return self._ok(await self.plugin.client.delete_comment(cid))
        except Exception as e:
            return self._err(str(e))

    async def list_pages(self):
        try:
            return self._ok(await self.plugin.client.list_pages())
        except Exception as e:
            return self._err(str(e))

    async def save_page(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.upsert_page(body))
        except Exception as e:
            return self._err(str(e))

    async def delete_page(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.delete_page(str(body.get("slug", ""))))
        except Exception as e:
            return self._err(str(e))

    async def list_widgets(self):
        try:
            return self._ok(await self.plugin.client.list_widgets())
        except Exception as e:
            return self._err(str(e))

    async def save_widget(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.upsert_widget(body))
        except Exception as e:
            return self._err(str(e))

    async def delete_widget(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.delete_widget(str(body.get("widget_key", ""))))
        except Exception as e:
            return self._err(str(e))

    async def get_settings(self):
        try:
            return self._ok(await self.plugin.client.get_settings())
        except Exception as e:
            return self._err(str(e))

    async def save_settings(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.update_settings(body))
        except Exception as e:
            return self._err(str(e))

    async def sync_anime(self):
        try:
            return self._ok(await self.plugin.client.sync_anime())
        except Exception as e:
            return self._err(str(e))

    async def meme_status(self):
        return self._ok(
            {
                "status": self.plugin.meme_service.get_status(),
                "pool": self.plugin.meme_service.get_builtin_pool(),
            }
        )

    async def save_meme_config(self):
        try:
            body = await request.get_json(silent=True) or {}
            if "mode" in body and body["mode"] in ("auto", "magpie_ferry", "builtin_pool", "disabled"):
                self.plugin.config["meme_mode"] = body["mode"]
            if "imgbed_folder" in body:
                self.plugin.config["imgbed_folder"] = str(body["imgbed_folder"]).strip()
            if "pool" in body and isinstance(body["pool"], list):
                self.plugin.meme_service.save_builtin_pool(body["pool"])
            elif hasattr(self.plugin.config, "save_config"):
                self.plugin.config.save_config()
            return self._ok({"status": self.plugin.meme_service.get_status()})
        except Exception as e:
            return self._err(str(e))

    async def get_templates(self):
        return self._ok({"templates": CRON_TEMPLATES})
