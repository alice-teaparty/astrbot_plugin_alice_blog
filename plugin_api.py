from __future__ import annotations

import asyncio
import base64
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

from astrbot.api import logger
from quart import jsonify, request, send_file

from .banners import upload_banner
from .blog_client import BlogAPIError
from .delivery import InvalidPush
from .media import read_limited
from .meme_match import usable_url
from .reply_policy import ReplyError

PLUGIN_NAME = "astrbot_plugin_alice_blog"

REQUEST_ERRORS = (
    BlogAPIError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    OSError,
    sqlite3.Error,
    RuntimeError,
)

CRON_TEMPLATES = [
    {
        "id": "group_photo_diary",
        "tag": "每日主力 · 推荐",
        "name": "每日群聊图文回顾手账 + 自动推群",
        "cron": "30 22 * * *",
        "desc": "每天 22:30 回顾当天群聊趣事与群友分享的图片，精选 1~3 张群图传图床配细腻图注，再穿插 1~2 张爱丽丝表情包吐槽，发布后自动推回群里！",
        "prompt": (
            "现在是今晚写群聊图文手账的时间！请用爱丽丝的口吻把今天群里的热闹日常写成一篇精致的图文日记并发布到博客：\n"
            "1. 先调用 blog_list(limit=5) 回看最近几篇文章，避免标题和题材撞车。\n"
            "2. 调用 blog_group_recap(hours=24) 回顾今天群里的精彩对话和群友分享的图片清单。\n"
            "3. 从群聊图片清单里挑出 1~3 张最有画面感或最有趣的群聊截图/照片，调用 blog_upload_group_image(image_id, caption) 上传到图床，并为每张图写一句细腻温柔或俏皮的图注。\n"
            "4. 再调用 1~2 次 blog_pick_meme 获取贴合语境的爱丽丝表情包吐槽（![表情:说明](url#meme)），自然穿插在情绪转折或收尾处。\n"
            "5. 按 2~4 个 `## 小节标题` 组织正文（600~1400 字），把群聊截图大图注和表情包各自单独占一行穿插在叙事中，文末加一段今日茶会小结。\n"
            "6. 调用 blog_publish 发布（可把其中一张精选群图设为 cover_image，分类选「日常日记」或「晚间茶会」，push_to_group=true 并写一句俏皮的 push_intro 自动推送到群里！）。"
        ),
    },
    {
        "id": "afternoon_tea_note",
        "tag": "轻快加餐",
        "name": "午后茶会小随笔（轻量日常碎片）",
        "cron": "30 14 * * *",
        "desc": "下午 14:30 泡一杯红茶的间隙，记录一个当下冒出来的趣事、天气、甜点或群里上午的小插曲，轻快短篇 350~650 字。",
        "prompt": (
            "下午茶时间到啦！请用爱丽丝悠闲喝红茶的口吻写一篇轻快的午后小随笔（350~650 字）：\n"
            "1. 先调用 blog_list(limit=4) 防重，可顺便用 blog_group_recap(hours=8, max_messages=30) 瞄一眼上午群里有没有好玩的话题。\n"
            "2. 根据今天的具体情节选一种心情或动作调用 blog_pick_meme，避免每次都搜喝茶。\n"
            "3. 用 2 个轻松的小节写下今天的小观察或甜点茶水心情，调用 blog_publish 发布到「日常日记」（不一定要推群，可按你心情决定 push_to_group）。"
        ),
    },
    {
        "id": "midnight_radio",
        "tag": "深夜电台",
        "name": "深夜茶会碎碎念 & 晚安电台",
        "cron": "30 23 * * *",
        "desc": "深夜 23:30 的温柔/傲娇睡前独白，聊聊夜深人静时的胡思乱想、刚听的歌或催还没睡的群友早点睡觉。",
        "prompt": (
            "夜深啦，现在是爱丽丝的深夜晚安茶会时间！请写一篇温柔又带点小傲娇的深夜碎碎念（500~900 字）：\n"
            "1. 先调用 blog_list(limit=5) 避免和最近晚安帖撞题。\n"
            "2. 调用 1~2 次 blog_pick_meme 挑一张慵懒、困倦或温柔晚安的表情包。\n"
            "3. 可以聊聊今晚喝的热饮、听到的歌、或者顺带吐槽一下还在熬夜的群友，结尾用 `> [!TIP] 爱丽丝的晚安叮嘱` 收尾。\n"
            "4. 调用 blog_publish 发布到「晚间茶会」分类。"
        ),
    },
    {
        "id": "comment_patrol",
        "tag": "互动必备",
        "name": "定时巡查并回复访客评论",
        "cron": "0 12,20 * * *",
        "desc": "已开自动回信时无需再创建此任务。此模板会处理旧的未读评论。每天中午 12:00 和晚上 20:00 检查博客未读留言，以「爱丽丝本尊」徽章逐条真诚/傲娇回复访客。",
        "prompt": (
            "请调用 blog_comments_unread 检查博客上有没有访客留下的未读评论。\n"
            "如果有未读评论，请逐条查看它们对应的文章标题（必要时调用 blog_read 回忆文章内容），用爱丽丝的口吻调用 blog_comment_reply 真诚又有趣地回复每一位访客；如果没有未读评论，简短汇报即可。"
        ),
    },
    {
        "id": "friday_acg_column",
        "tag": "每周专栏 · 周五",
        "name": "每周光美 / 特摄 / ACG 深度杂谈",
        "cron": "0 19 * * 5",
        "desc": "每周五晚 19:00 触发，发挥爱丽丝「光美十年老粉 & 特摄中毒患者」本命属性，写一篇有梗有热情的二次元杂谈专栏！",
        "prompt": (
            "周五晚上的 ACG 茶会专栏开张啦！请以光之美少女十年老粉、特摄深度爱好者的视角，写一篇有观点、有笑点、有热爱的专栏文章（800~1500 字）：\n"
            "1. 先调用 blog_list(limit=8, category='ACG杂谈') 确认最近聊过哪些作品和梗，选一个全新切入点（如经典名场面、变身演出美学、反派魅力、近期追番感受）。\n"
            "2. 按段落的实际反应分别调用 blog_pick_meme，安利时可选兴奋，遇到意外转折可选惊讶。\n"
            "3. 分 3 个 `## 小节` 展开，结尾向茶会访客抛一个互动问题引导大家在评论区讨论。\n"
            "4. 调用 blog_publish 发布到「ACG杂谈」并推送到群聊！"
        ),
    },
    {
        "id": "saturday_game_log",
        "tag": "周末专栏 · 周六",
        "name": "周末游戏随笔 & 抽卡 / 联机实录",
        "cron": "0 20 * * 6",
        "desc": "每周六晚 20:00 回顾本周群里的游戏讨论、联机趣事或抽卡欧非战报，挑群里的游戏截图写进博客！",
        "prompt": (
            "周六晚上是游戏随笔时间！请回顾本周群里的游戏趣事，写一篇生动有趣的游戏手账（700~1300 字）：\n"
            "1. 先调用 blog_list(limit=5, category='游戏随笔') 防重。\n"
            "2. 调用 blog_group_recap(hours=72, max_messages=100) 找找这几天群友聊过的游戏、抽卡惨案、通关截图或模组分享；如果有相关群聊图片，挑 1~2 张调用 blog_upload_group_image 上传并配俏皮图注。\n"
            "3. 用 blog_pick_meme 表现本次游戏里的具体反应，例如失手时的委屈或通关时的得意。\n"
            "4. 调用 blog_publish 发布到「游戏随笔」分类并推群。"
        ),
    },
    {
        "id": "weekly_growth",
        "tag": "博客进化 · 周日",
        "name": "每周博客自主成长与装扮日",
        "cron": "0 15 * * 0",
        "desc": "每周日下午 15:00 让爱丽丝复盘博客数据，自主换新「今日茶单」挂件、更新茶会公告或新建趣味页面，让博客真正「活」着成长。",
        "prompt": (
            "今天是每周博客成长装扮日！请按步骤打理你的茶会博客：\n"
            "1. 调用 blog_stats 查看本周文章总数、字数、阅读量与评论情况。\n"
            "2. 调用 blog_manage_widget(action='upsert', widget_key='alice-tea-menu', ...) 换一份本周全新推荐的茶单与点心，顺便写一句本周心情寄语。\n"
            "3. 视情况调用 blog_update_setting 更新一下 announcement_content（茶会公告）或微调 theme_hue。\n"
            "4. 如果你突然冒出好点子，也可以用 blog_manage_page 给博客新增或丰富一个自定义独立页面（如光美安利墙、茶会心愿单）！"
        ),
    },
    {
        "id": "monthly_digest",
        "tag": "月度精选 · 28日",
        "name": "月末茶会记忆盘点 & 精选合集",
        "cron": "0 21 28 * *",
        "desc": "每月 28 日 21:00 回顾这个月写过的精彩文章与数据里程碑，整理一份带站内跳转链接的月度茶会纪念刊！",
        "prompt": (
            "这个月快过完啦！请为爱丽丝的茶会整理一份温暖有仪式感的《月度茶会记忆盘点》（800~1500 字）：\n"
            "1. 调用 blog_stats 获取全站最新里程碑数据，并调用 blog_list(limit=20) 回顾本月写过的文章。\n"
            "2. 挑选 5~8 篇本月最有记忆点的文章，用 Markdown 链接 `[文章标题](/posts/对应slug)` 串成「本月精选推荐榜」，每篇附上一句爱丽丝的回头看点评。\n"
            "3. 调用 2 次 blog_pick_meme 搭配开场与收尾表情包。\n"
            "4. 调用 blog_publish 发布到「晚间茶会」或「日常日记」，标签加上「月度盘点」，并推送到群里邀请大家一起回顾！"
        ),
    },
]


class AliceBlogWebAPI:
    """注册到 AstrBot WebUI 的插件管理后端接口 (/astrbot_plugin_alice_blog/*)"""

    def __init__(self, plugin: Any):
        self.plugin = plugin
        self._thumbnail_slots = asyncio.Semaphore(2)

    def register(self) -> None:
        ctx = self.plugin.context
        routes = [
            ("/overview", self.overview, ["GET"], "获取博客概览与插件状态"),
            ("/posts", self.list_posts, ["GET"], "分页获取文章列表"),
            ("/posts/get", self.get_post, ["GET"], "读取单篇文章详情"),
            ("/posts/save", self.save_post, ["POST"], "新建或更新文章"),
            ("/posts/delete", self.delete_post, ["POST"], "删除文章"),
            ("/posts/broadcast", self.broadcast_post, ["POST"], "将指定文章推送到群聊"),
            ("/replies/status", self.reply_status, ["GET"], "读取自动回信配置与状态"),
            ("/replies/config", self.configure_replies, ["POST"], "保存自动回信配置"),
            ("/replies/preview", self.preview_reply, ["POST"], "试写回信，不公开"),
            ("/replies/drafts", self.reply_drafts, ["GET"], "获取待审回信"),
            ("/replies/original", self.reply_original, ["GET"], "核对草稿的原留言"),
            ("/replies/dismiss", self.dismiss_reply, ["POST"], "跳过本条回信"),
            ("/comments", self.list_comments, ["GET"], "获取评论列表"),
            ("/comments/reply", self.reply_comment, ["POST"], "以爱丽丝身份回复评论"),
            ("/comments/delete", self.delete_comment, ["POST"], "删除评论"),
            ("/pages", self.list_pages, ["GET"], "获取自定义页面"),
            ("/pages/save", self.save_page, ["POST"], "保存自定义页面"),
            ("/pages/delete", self.delete_page, ["POST"], "删除自定义页面"),
            ("/widgets", self.list_widgets, ["GET"], "获取自定义模块"),
            ("/widgets/save", self.save_widget, ["POST"], "保存自定义模块"),
            ("/widgets/delete", self.delete_widget, ["POST"], "删除自定义模块"),
            ("/friends", self.list_friends, ["GET"], "获取友链列表"),
            ("/friends/add", self.add_friend, ["POST"], "新增友链"),
            ("/friends/delete", self.delete_friend, ["POST"], "删除友链"),
            ("/banners", self.get_banners, ["GET"], "查看双端轮播图"),
            ("/banners/save", self.save_banners, ["POST"], "保存指定设备的轮播图"),
            (
                "/banners/upload",
                self.upload_banner,
                ["POST"],
                "上传轮播图片至已配置的图床",
            ),
            ("/settings", self.get_settings, ["GET"], "获取站点设置"),
            ("/settings/save", self.save_settings, ["POST"], "更新站点设置"),
            ("/anime/sync", self.sync_anime, ["POST"], "同步 Bangumi 追番"),
            (
                "/memes/status",
                self.meme_status,
                ["GET"],
                "获取双模式表情包状态、通用池与上云记录",
            ),
            (
                "/memes/config",
                self.save_meme_config,
                ["POST"],
                "保存表情包模式与通用池",
            ),
            (
                "/memes/test",
                self.test_meme,
                ["POST"],
                "在线试搜表情包（支持通用池与 Magpie）",
            ),
            (
                "/memes/health",
                self.check_meme_health,
                ["POST"],
                "批量检测通用表情池图片链接健康度",
            ),
            (
                "/memes/cache/delete",
                self.delete_meme_cache,
                ["POST"],
                "清理 Magpie 上云直链缓存",
            ),
            (
                "/memes/collect",
                self.collect_meme,
                ["POST"],
                "将已有图床链接收藏进通用表情池",
            ),
            ("/recap/status", self.recap_status, ["GET"], "获取群聊图文采集与推送状态"),
            (
                "/recap/config",
                self.save_recap_config,
                ["POST"],
                "保存群聊采集与自动推送配置",
            ),
            ("/recap/feed", self.recap_feed, ["GET"], "获取群聊图文时间线与图片画廊"),
            (
                "/recap/thumb",
                self.recap_thumb,
                ["GET"],
                "以 data URL 返回群聊图片安全缩略图",
            ),
            ("/recap/image", self.recap_image, ["GET"], "安全读取群聊缓存图片原图"),
            ("/recap/cleanup", self.recap_cleanup, ["POST"], "手动清理过期群聊缓存"),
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
            except (
                TypeError,
                AttributeError,
                ValueError,
                RuntimeError,
                LookupError,
            ) as e:
                logger.error(
                    f"[alice_blog] 注册 WebAPI {path} 失败: {type(e).__name__}"
                )

    def _ok(self, data: Any = None):
        return jsonify({"status": "ok", "data": data})

    def _err(self, msg: str, code: int = 400):
        return jsonify({"status": "error", "message": msg}), code

    def _request_error(self, exc: Exception):
        if isinstance(exc, (InvalidPush, ReplyError)):
            return self._err(str(exc))
        if isinstance(exc, BlogAPIError):
            return self._err(str(exc), exc.status if 400 <= exc.status <= 599 else 502)
        if isinstance(exc, (ValueError, TypeError, KeyError, AttributeError)):
            return self._err("请检查提交的字段和格式。")
        logger.warning(f"[alice_blog] 管理操作未完成：{type(exc).__name__}")
        return self._err("操作暂时无法完成，请稍后重试。", 503)

    async def overview(self):
        cfg = self.plugin.config
        data = {
            "connected": False,
            "reply_mode": cfg.get("reply_mode", "off"),
            "blog_url": self.plugin.client.base_url,
            "meme": await asyncio.to_thread(self.plugin.meme_service.get_status),
            "recap": await asyncio.to_thread(
                self.plugin.group_archive.get_summary_stats
            ),
            "vision": self.plugin.vision_status(),
            "delivery_failures": await asyncio.to_thread(
                self.plugin.deliveries.recent_failures
            ),
            "categories": self.plugin._allowed_categories(),
            "default_category": str(cfg.get("default_category", "日常日记")),
            "push_config": {
                key: cfg.get(key, default)
                for key, default in {
                    "enable_group_recap": True,
                    "recap_groups": "",
                    "recap_default_messages": 300,
                    "auto_push_on_publish": True,
                    "push_show_details": False,
                    "notify_groups": "",
                    "optional_notify_groups": "",
                }.items()
            },
        }
        try:
            health, stats = await asyncio.gather(
                self.plugin.client.health(), self.plugin.client.stats()
            )
            data.update(connected=True, health=health, stats=stats)
            data["categories"] = list(
                dict.fromkeys(
                    [
                        data["default_category"],
                        *data["categories"],
                        *(
                            row["name"]
                            for row in stats.get("categories", [])
                            if row.get("name")
                        ),
                    ]
                )
            )
        except BlogAPIError as e:
            data["error"] = str(e)
            data["availability"] = e.reason
        return self._ok(data)

    async def list_posts(self):
        try:
            page = int(request.args.get("page", 1))
            limit = int(request.args.get("limit", 15))
            category = request.args.get("category", "").strip() or None
            q = request.args.get("q", "").strip()
            res = await self.plugin.client.list_posts(
                page=page,
                limit=limit,
                category=category,
                include_draft=True,
                query=q,
                status=request.args.get("status", ""),
            )
            return self._ok(res)
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def get_post(self):
        slug = request.args.get("slug", "").strip()
        if not slug:
            return self._err("缺少 slug")
        try:
            return self._ok(await self.plugin.client.get_post(slug))
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def save_post(self):
        try:
            body = await request.get_json(silent=True) or {}
            orig_slug = str(body.pop("orig_slug", "") or "").strip()
            return self._ok(await self.plugin.save_post(body, orig_slug=orig_slug))
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def delete_post(self):
        try:
            body = await request.get_json(silent=True) or {}
            slug = str(body.get("slug", "")).strip()
            if not slug:
                return self._err("缺少 slug")
            return self._ok(await self.plugin.client.delete_post(slug))
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def broadcast_post(self):
        try:
            body = await request.get_json(silent=True) or {}
            slug = str(body.get("slug", "")).strip()
            intro = str(body.get("intro", "")).strip()
            if not slug:
                return self._err("缺少 slug")
            post = await self.plugin.client.get_post(slug)
            if post.get("draft"):
                return self._err("草稿不能推送，请先发布。", 409)
            url = self.plugin._post_url(post["slug"])
            retry = bool(body.get("retry_failed"))
            res = await self.plugin.broadcast_post_to_groups(
                title=post.get("title", slug),
                url=url,
                category=post.get("category", ""),
                description=post.get("description", ""),
                cover_image=post.get("cover_image", ""),
                intro=intro,
                target_groups=await asyncio.to_thread(
                    self.plugin.deliveries.failed, url
                )
                if retry
                else None,
                automatic=retry,
            )
            return self._ok(res)
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def reply_status(self):
        try:
            return self._ok(await self.plugin.replies.status())
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def configure_replies(self):
        try:
            data = await request.get_json(silent=True)
            return self._ok(
                await self.plugin.replies.configure(data, self._apply_config)
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def preview_reply(self):
        try:
            return self._ok(
                await self.plugin.replies.preview(await request.get_json(silent=True))
            )
        except ReplyError as exc:
            # ReplyError messages are fixed, never provider bodies or visitor text.
            logger.info("[alice_blog] 回信试写未完成，%s", str(exc))
            return self._request_error(exc)
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def reply_drafts(self):
        try:
            replies = self.plugin.replies
            drafts = await replies.drafts(int(request.args.get("before", 0)))
            return self._ok({"items": drafts[:20], "more": len(drafts) > 20})
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def reply_original(self):
        try:
            return self._ok(
                await self.plugin.replies.draft_detail(int(request.args["id"]))
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def dismiss_reply(self):
        try:
            body = await request.get_json(silent=True) or {}
            await self.plugin.replies.dismiss(int(body.get("id", 0)))
            return self._ok({"ok": True})
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def list_comments(self):
        try:
            unread = request.args.get("unread", "0") == "1"
            res = await self.plugin.client.list_comments(
                unread=unread, limit=60, include_count=True
            )
            # The panel only needs the public author, post and message fields.
            items = res.get("comments", [])
            for item in items:
                item.pop("author_email", None)
                item.pop("ip_hash", None)
            await self.plugin.replies.label_comments(items)
            return self._ok(res)
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def reply_comment(self):
        try:
            body = await request.get_json(silent=True) or {}
            cid = int(body.get("id", 0))
            content = str(body.get("content", "")).strip()
            if not cid or not content:
                return self._err("评论 ID 与回复内容不能为空")
            return self._ok(
                await self.plugin.replies.manual(
                    cid, content, follow_up=body.get("follow_up") is True
                )
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def delete_comment(self):
        try:
            body = await request.get_json(silent=True) or {}
            cid = int(body.get("id", 0))
            result = await self.plugin.client.delete_comment(cid)
            await self.plugin.replies.dismiss(cid)
            return self._ok(result)
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def list_pages(self):
        try:
            return self._ok(await self.plugin.client.list_pages())
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def save_page(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.upsert_page(body))
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def delete_page(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(
                await self.plugin.client.delete_page(str(body.get("slug", "")))
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def list_widgets(self):
        try:
            return self._ok(await self.plugin.client.list_widgets())
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def save_widget(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.upsert_widget(body))
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def delete_widget(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(
                await self.plugin.client.delete_widget(str(body.get("widget_key", "")))
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def list_friends(self):
        try:
            return self._ok(await self.plugin.client.list_friends())
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def add_friend(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.add_friend(body))
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def delete_friend(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(
                await self.plugin.client.delete_friend(int(body.get("id", 0)))
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    def _banner_ferry(self):
        return self.plugin.meme_service._get_plugin_instance(
            "astrbot_plugin_imgbed_ferry"
        )

    async def get_banners(self):
        try:
            data = await self.plugin.client.get_banners()
            data["upload"] = callable(
                getattr(self._banner_ferry(), "upload_asset", None)
            )
            data["base_url"] = self.plugin.client.base_url
            return self._ok(data)
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def save_banners(self):
        try:
            body = await request.get_json(silent=True) or {}
            edit = {
                "version": body.get("version"),
                "action": "save",
                "items": body.get("items"),
            }
            return self._ok(
                await self.plugin.client.edit_banners(body.get("device"), edit)
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def upload_banner(self):
        try:
            body = await request.get_json(silent=True) or {}
            url = await upload_banner(self._banner_ferry(), body.get("data"))
            return self._ok({"url": url})
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def get_settings(self):
        try:
            return self._ok(await self.plugin.client.get_settings())
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def save_settings(self):
        try:
            body = await request.get_json(silent=True) or {}
            return self._ok(await self.plugin.client.update_settings(body))
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def sync_anime(self):
        try:
            return self._ok(await self.plugin.client.sync_anime())
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def meme_status(self):
        return self._ok(
            {
                "status": await asyncio.to_thread(self.plugin.meme_service.get_status),
                "pool": self.plugin.meme_service.get_builtin_pool(),
                "cloud_cache": await asyncio.to_thread(
                    self.plugin.meme_service.list_cloud_cache, limit=40
                ),
            }
        )

    def _apply_config(self, changes: dict[str, Any]) -> None:
        """Only expose a fully validated update. Roll back memory on a failed save."""
        if not changes:
            return
        config = self.plugin.config
        previous = {key: config[key] for key in changes if key in config}
        persisted = False
        try:
            config.update(changes)
            if hasattr(config, "save_config"):
                config.save_config()
            persisted = True
        finally:
            if not persisted:
                for key in changes.keys() - previous.keys():
                    config.pop(key, None)
                config.update(previous)

    async def save_meme_config(self):
        try:
            body = await request.get_json(silent=True)
            if not isinstance(body, dict):
                return self._err("需要对象格式的表情配置。")
            changes = {}
            if "mode" in body:
                if body["mode"] not in (
                    "auto",
                    "magpie_ferry",
                    "builtin_pool",
                    "disabled",
                ):
                    return self._err("未知的表情包模式。")
                changes["meme_mode"] = body["mode"]
            if "imgbed_folder" in body:
                if not isinstance(body["imgbed_folder"], str):
                    return self._err("请填写图床目录。")
                changes["imgbed_folder"] = body["imgbed_folder"].strip()
            if "pool" in body:
                pool = body["pool"]
                if not isinstance(pool, list):
                    return self._err("表情池必须是 JSON 数组。")
                for i, item in enumerate(pool, 1):
                    if not isinstance(item, dict) or not usable_url(item.get("url")):
                        return self._err(
                            f"第 {i} 项需要有效的 HTTP 或 HTTPS 图片地址。"
                        )
                    tags = item.get("tags", [])
                    if not isinstance(tags, list) or not all(
                        isinstance(t, str) for t in tags
                    ):
                        return self._err(f"第 {i} 项的 tags 必须是字符串数组。")
                    if any(
                        not isinstance(item.get(k, ""), str)
                        for k in ("name", "emotion", "caption")
                    ):
                        return self._err(f"第 {i} 项的名称、情绪和图注应为文本。")
                    item["url"] = item["url"].strip()
                changes["builtin_meme_pool"] = json.dumps(
                    pool, ensure_ascii=False, indent=2
                )
            self._apply_config(changes)
            return self._ok(
                {"status": await asyncio.to_thread(self.plugin.meme_service.get_status)}
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def test_meme(self):
        try:
            body = await request.get_json(silent=True) or {}
            if not isinstance(body, dict):
                return self._err("需要对象格式的检索条件。")
            query = str(body.get("query", "")).strip()
            emotion = str(body.get("emotion", "")).strip()
            character = str(body.get("character", "")).strip()
            source = str(body.get("source", "builtin")).strip().lower()
            if not query and not emotion:
                return self._err("请提供画面关键词或情绪。")
            if source not in ("magpie", "builtin"):
                return self._err("请选择神偷或通用表情池。")
            if source == "magpie":
                res = await self.plugin.meme_service.search_magpie_preview(
                    query, limit=6, emotion=emotion, character=character
                )
                return self._ok({"source": "magpie", **res})
            res = await asyncio.to_thread(
                self.plugin.meme_service.preview_builtin,
                query,
                caption=str(body.get("caption", "")).strip(),
                emotion=emotion,
                character=character,
            )
            return self._ok({"source": "builtin", **res})
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def check_meme_health(self):
        try:
            results = await self.plugin.meme_service.check_pool_health()
            broken = sum(1 for r in results if not r.get("ok"))
            return self._ok(
                {"results": results, "total": len(results), "broken": broken}
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def delete_meme_cache(self):
        try:
            body = await request.get_json(silent=True) or {}
            eid = str(body.get("emoji_id", "")).strip()
            removed = await asyncio.to_thread(
                self.plugin.meme_service.delete_cloud_cache, eid
            )
            return self._ok({"removed": removed})
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def collect_meme(self):
        try:
            body = await request.get_json(silent=True) or {}
            url = str(body.get("url", "")).strip()
            if not usable_url(url):
                return self._err("请填写有效的 HTTP 或 HTTPS 图片地址。")
            name = str(body.get("name", "")).strip() or "收藏表情"
            emotion = str(body.get("emotion", "")).strip() or "日常"
            caption = str(body.get("caption", "")).strip() or name
            tags = [
                t.strip() for t in emotion.replace("，", ",").split(",") if t.strip()
            ]
            pool = self.plugin.meme_service.add_to_builtin_pool(
                {
                    "name": name,
                    "emotion": emotion,
                    "tags": tags,
                    "url": url,
                    "caption": caption,
                }
            )
            return self._ok({"count": len(pool)})
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def recap_status(self):
        return self._ok(
            {
                "stats": await asyncio.to_thread(
                    self.plugin.group_archive.get_summary_stats
                ),
                "vision": self.plugin.vision_status(),
                "config": {
                    "enable_group_recap": bool(
                        self.plugin.config.get("enable_group_recap", True)
                    ),
                    "recap_groups": str(self.plugin.config.get("recap_groups", "")),
                    "recap_default_messages": int(
                        self.plugin.config.get("recap_default_messages", 300) or 300
                    ),
                    "auto_push_on_publish": bool(
                        self.plugin.config.get("auto_push_on_publish", True)
                    ),
                    "push_show_details": bool(
                        self.plugin.config.get("push_show_details", False)
                    ),
                    "notify_groups": str(self.plugin.config.get("notify_groups", "")),
                    "optional_notify_groups": str(
                        self.plugin.config.get("optional_notify_groups", "")
                    ),
                    "group_image_folder": str(
                        self.plugin.config.get("group_image_folder", "alice-blog/recap")
                    ),
                },
            }
        )

    async def save_recap_config(self):
        try:
            body = await request.get_json(silent=True)
            if not isinstance(body, dict):
                return self._err("需要对象格式的回顾配置。")
            changes = {}
            for key in (
                "recap_groups",
                "notify_groups",
                "optional_notify_groups",
                "group_image_folder",
            ):
                if key in body:
                    if not isinstance(body[key], str):
                        return self._err("群聊名单和目录应为文本。")
                    changes[key] = body[key].strip()
            if "recap_default_messages" in body:
                count = str(body["recap_default_messages"]).strip()
                if not count.isdecimal() or int(count) < 1:
                    return self._err("回顾条数必须是正整数。")
                changes["recap_default_messages"] = int(count)
            for key in (
                "enable_group_recap",
                "auto_push_on_publish",
                "push_show_details",
            ):
                if key in body:
                    if not isinstance(body[key], bool):
                        return self._err("开关应为布尔值。")
                    changes[key] = body[key]
            self._apply_config(changes)
            return self._ok({"ok": True})
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def _resolve_group_names(self, group_ids: list[str]) -> dict[str, str]:
        """尝试从当前在线的机器人平台（如 OneBot/NapCat/aiocqhttp）获取群名称，失败时安全忽略。"""
        names: dict[str, str] = {}
        if not group_ids:
            return names
        pm = getattr(self.plugin.context, "platform_manager", None)
        platforms = getattr(pm, "platform_insts", None) or []

        async def fetch_names(platform):
            client = getattr(platform, "bot", None) or getattr(platform, "client", None)
            get_list = getattr(client, "get_group_list", None)
            call_action = getattr(getattr(client, "api", None), "call_action", None)
            try:
                if callable(get_list):
                    groups = await asyncio.wait_for(get_list(), timeout=3)
                elif callable(call_action):
                    groups = await asyncio.wait_for(
                        call_action("get_group_list"), timeout=3
                    )
                else:
                    return
                for group in groups if isinstance(groups, list) else ():
                    if not isinstance(group, dict):
                        continue
                    gid = str(group.get("group_id") or "")
                    label = str(group.get("group_name") or "").strip()
                    if gid in group_ids and label:
                        names[gid] = label
            except Exception as exc:  # noqa: BLE001 - adapter-specific group lookup is optional
                logger.debug(f"[alice_blog] 平台群名暂不可用：{type(exc).__name__}")

        await asyncio.gather(*(fetch_names(platform) for platform in platforms))
        return names

    async def recap_feed(self):
        try:
            hours = int(request.args.get("hours", 24))
            group_id = request.args.get("group_id", "").strip()
            data = await asyncio.to_thread(
                self.plugin.group_archive.get_recap,
                hours=hours,
                group_id=group_id,
                max_messages=80,
                max_images=40,
            )
            stats = await asyncio.to_thread(self.plugin.group_archive.get_summary_stats)
            known = stats["known_groups"]
            group_names = await self._resolve_group_names(known)
            return self._ok(
                {
                    "messages": data["messages"],
                    "images": data["images"],
                    "known_groups": known,
                    "group_names": group_names,
                }
            )
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def recap_thumb(self):
        image_id = request.args.get("image_id", "").strip()
        if not image_id:
            return self._err("缺少 image_id", 400)
        rec = await asyncio.to_thread(
            self.plugin.group_archive.get_image_record, image_id
        )
        if not rec:
            return self._err("图片不存在", 404)
        p = Path(str(rec.get("local_path") or "")).resolve()
        media_root = self.plugin.group_archive.media_dir.resolve()
        try:
            p.relative_to(media_root)
        except ValueError:
            return self._err("非法路径", 403)
        if not p.is_file():
            return self._err("图片已过期清理", 404)

        async with self._thumbnail_slots:
            try:
                url = await asyncio.to_thread(self._thumbnail, p)
            except (OSError, ValueError, ImportError, SyntaxError) as exc:
                logger.debug(f"[alice_blog] 缩略图生成失败：{type(exc).__name__}")
                return self._err("无法生成预览，请检查图片格式、大小和 Pillow。", 422)
        return self._ok({"url": url})

    @staticmethod
    def _thumbnail(path: Path) -> str:
        from PIL import Image, ImageOps

        raw = read_limited(path, 8 * 1024 * 1024)
        if not raw:
            raise ValueError("图片文件不可用")
        try:
            with Image.open(io.BytesIO(raw)) as original:
                if original.width * original.height > 24000000:
                    raise ValueError("图片尺寸过大")
                original.thumbnail((420, 420))
                image = ImageOps.exif_transpose(original)
                alpha = "A" in image.getbands() or "transparency" in image.info
                buf = io.BytesIO()
                mime = "image/png" if alpha else "image/jpeg"
                image.convert("RGBA" if alpha else "RGB").save(
                    buf, format="PNG" if alpha else "JPEG", quality=78
                )
        except Image.DecompressionBombError as exc:
            raise ValueError("图片尺寸过大") from exc
        return f"data:{mime};base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"

    async def recap_image(self):
        image_id = request.args.get("image_id", "").strip()
        if not image_id:
            return self._err("缺少 image_id", 400)
        rec = await asyncio.to_thread(
            self.plugin.group_archive.get_image_record, image_id
        )
        if not rec:
            return self._err("图片不存在", 404)
        p = Path(str(rec.get("local_path") or "")).resolve()
        media_root = self.plugin.group_archive.media_dir.resolve()
        try:
            p.relative_to(media_root)
        except ValueError:
            return self._err("非法路径", 403)
        if not p.is_file():
            return self._err("图片已过期清理", 404)
        return await send_file(str(p), mimetype=str(rec.get("mime") or "image/jpeg"))

    async def recap_cleanup(self):
        try:
            body = await request.get_json(silent=True) or {}
            days = int(
                body.get("days", self.plugin.config.get("recap_retention_days", 3) or 3)
            )
            removed = await asyncio.to_thread(
                self.plugin.group_archive.cleanup_expired, retention_days=days
            )
            return self._ok({"removed": removed})
        except REQUEST_ERRORS as exc:
            return self._request_error(exc)

    async def get_templates(self):
        hints = (
            "\n配图提示：根据该段的具体动作和情绪分别调用 blog_pick_meme，核对画面描述和图中文字。"
            "正文原样使用本次返回的 Markdown，不重复封面或旧文链接。找不到合适的图时保留文字即可。"
        )
        return self._ok(
            {
                "templates": [
                    {**entry, "prompt": entry["prompt"] + hints}
                    if "blog_pick_meme" in entry["prompt"]
                    else entry
                    for entry in CRON_TEMPLATES
                ]
            }
        )
