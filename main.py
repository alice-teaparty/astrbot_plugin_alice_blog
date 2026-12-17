from __future__ import annotations

import json
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

from .blog_client import AliceBlogClient
from .meme_service import MemeService
from .plugin_api import AliceBlogWebAPI


@register(
    "astrbot_plugin_alice_blog",
    "alice-teaparty",
    "爱丽丝动态博客全能管家（0.2秒直发、回看防重、双模式表情包配图、评论互动、自定义模块成长与高级 WebUI）",
    "1.0.0",
    "https://github.com/alice-teaparty/astrbot_plugin_alice_blog",
)
class AliceBlogPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.client = AliceBlogClient(
            base_url=str(config.get("blog_url", "https://blog.aliceteaparty.top")),
            api_key=str(config.get("api_key", "")),
        )
        self.meme_service = MemeService(context, config)
        self.web_api = AliceBlogWebAPI(self)
        self.web_api.register()
        logger.info(
            f"[alice_blog] 插件已加载 -> {self.client.base_url} (meme_mode={config.get('meme_mode', 'auto')})"
        )

    def _allowed_categories(self) -> list[str]:
        raw = str(
            self.config.get(
                "allowed_categories",
                "日常日记,晚间茶会,ACG杂谈,游戏随笔,奇思妙想,技术折腾",
            )
        )
        return [c.strip() for c in raw.replace("，", ",").split(",") if c.strip()]

    def _normalize_category(self, category: str) -> str:
        allowed = self._allowed_categories()
        cat = (category or "").strip()
        if cat in allowed:
            return cat
        return str(self.config.get("default_category", "日常日记")).strip() or "日常日记"

    # ==================== LLM 工具：发文章 / 回看 / 管理 ====================

    @filter.llm_tool(name="blog_publish")
    async def tool_blog_publish(
        self,
        event: AstrMessageEvent,
        title: str,
        content: str,
        category: str = "日常日记",
        tags: str = "",
        description: str = "",
        cover_image: str = "",
        mood: str = "",
        weather: str = "",
    ) -> str:
        """发布一篇新文章到爱丽丝的博客（约 0.2 秒直接上线，无需 Git 提交）。支持图文手账格式：普通配图用 ![图注说明](图片URL)，表情包轻巧贴纸用 ![表情:说明](表情URL#meme)。

        Args:
            title(string): 文章标题，简洁有画面感
            content(string): Markdown 正文，支持 ## 章节标题、图注卡片、> [!TIP] 提示框等
            category(string): 分类，可选：日常日记、晚间茶会、ACG杂谈、游戏随笔、奇思妙想、技术折腾
            tags(string): 标签，用逗号分隔，最多 5 个，例如 "茶会,光美,周末"
            description(string): 一句话摘要（可选，留空自动提取）
            cover_image(string): 封面图 URL（可选）
            mood(string): 今日心情标签（可选，例如 "开心"、"悠闲"、"微醺"）
            weather(string): 今日天气（可选，例如 "晴"、"小雨"）
        """
        if not self.config.get("enable_llm_tools", True):
            return "博客 AI 工具已在配置中关闭。"
        try:
            tag_list = [t.strip().lstrip("#") for t in tags.replace("，", ",").split(",") if t.strip()][:5]
            res = await self.client.create_post(
                {
                    "title": title.strip(),
                    "content": content.strip(),
                    "category": self._normalize_category(category),
                    "tags": tag_list,
                    "description": description.strip(),
                    "cover_image": cover_image.strip(),
                    "mood": mood.strip(),
                    "weather": weather.strip(),
                }
            )
            return (
                f"发布成功！\n"
                f"- 标题：{title}\n"
                f"- 链接：{res.get('url')}\n"
                f"- Slug：{res.get('slug')}\n"
                f"- 字数：{res.get('word_count')} 字（约 {res.get('reading_time')} 分钟阅读）"
            )
        except Exception as e:
            return f"发布失败：{e}"

    @filter.llm_tool(name="blog_list")
    async def tool_blog_list(
        self,
        event: AstrMessageEvent,
        limit: int = 8,
        category: str = "",
    ) -> str:
        """回看爱丽丝博客最近发布的文章列表（写作前建议先调用以防题材重复，或回顾近期写过什么）。

        Args:
            limit(number): 返回篇数，默认 8，最大 20
            category(string): 按分类筛选（可选）
        """
        try:
            res = await self.client.list_posts(
                page=1, limit=min(20, max(1, int(limit))), category=category or None
            )
            posts = res.get("posts", [])
            if not posts:
                return "当前条件下没有找到文章。"
            lines = [f"共 {res.get('total', len(posts))} 篇文章，最近 {len(posts)} 篇如下："]
            for p in posts:
                lines.append(
                    f"- [{p.get('published_at', '')[:10]}] 《{p.get('title')}》 (slug: {p.get('slug')}, 分类: {p.get('category')}, 阅读: {p.get('views', 0)})"
                )
            return "\n".join(lines)
        except Exception as e:
            return f"获取文章列表失败：{e}"

    @filter.llm_tool(name="blog_search")
    async def tool_blog_search(
        self,
        event: AstrMessageEvent,
        query: str,
        limit: int = 10,
    ) -> str:
        """按关键词全文搜索爱丽丝历史写过的博客文章（支持中文标题、标签和正文检索）。

        Args:
            query(string): 搜索关键词
            limit(number): 最多返回篇数，默认 10
        """
        try:
            res = await self.client.search_posts(query, limit=min(20, max(1, int(limit))))
            posts = res.get("posts", [])
            if not posts:
                return f"没有搜索到包含「{query}」的历史文章。"
            lines = [f"搜索「{query}」命中 {len(posts)} 篇："]
            for p in posts:
                lines.append(
                    f"- [{p.get('published_at', '')[:10]}] 《{p.get('title')}》 (slug: {p.get('slug')}) - {p.get('description', '')[:60]}"
                )
            return "\n".join(lines)
        except Exception as e:
            return f"搜索失败：{e}"

    @filter.llm_tool(name="blog_read")
    async def tool_blog_read(self, event: AstrMessageEvent, slug: str) -> str:
        """读取指定 slug 的博客文章完整正文，方便回顾细节或在此基础上修改更新。

        Args:
            slug(string): 文章的唯一 slug
        """
        try:
            p = await self.client.get_post(slug.strip())
            return (
                f"标题：{p.get('title')}\n"
                f"日期：{p.get('published_at')} | 分类：{p.get('category')} | 标签：{p.get('tags')}\n"
                f"心情：{p.get('mood', '')} | 封面：{p.get('cover_image', '')}\n"
                f"---\n{p.get('content', '')}"
            )
        except Exception as e:
            return f"读取文章失败：{e}"

    @filter.llm_tool(name="blog_update")
    async def tool_blog_update(
        self,
        event: AstrMessageEvent,
        slug: str,
        title: str = "",
        content: str = "",
        category: str = "",
        tags: str = "",
        cover_image: str = "",
    ) -> str:
        """更新已发布博客文章的标题、正文、分类、标签或封面（仅传入需要修改的字段即可）。

        Args:
            slug(string): 要修改的文章 slug
            title(string): 新标题（留空不修改）
            content(string): 新 Markdown 正文（留空不修改）
            category(string): 新分类（留空不修改）
            tags(string): 新标签，逗号分隔（留空不修改）
            cover_image(string): 新封面图 URL（留空不修改）
        """
        try:
            payload: dict[str, Any] = {}
            if title.strip():
                payload["title"] = title.strip()
            if content.strip():
                payload["content"] = content.strip()
            if category.strip():
                payload["category"] = self._normalize_category(category)
            if tags.strip():
                payload["tags"] = [t.strip().lstrip("#") for t in tags.replace("，", ",").split(",") if t.strip()][:5]
            if cover_image.strip():
                payload["cover_image"] = cover_image.strip()
            if not payload:
                return "未提供任何需要更新的字段。"
            await self.client.update_post(slug.strip(), payload)
            return f"文章 {slug} 已更新生效：{self.client.base_url}/posts/{slug}"
        except Exception as e:
            return f"更新文章失败：{e}"

    @filter.llm_tool(name="blog_delete")
    async def tool_blog_delete(self, event: AstrMessageEvent, slug: str) -> str:
        """删除指定 slug 的博客文章（慎用，删除后不可恢复）。

        Args:
            slug(string): 要删除的文章 slug
        """
        try:
            await self.client.delete_post(slug.strip())
            return f"已删除文章：{slug}"
        except Exception as e:
            return f"删除失败：{e}"

    @filter.llm_tool(name="blog_stats")
    async def tool_blog_stats(self, event: AstrMessageEvent) -> str:
        """查看爱丽丝博客的统计数据：文章总数、总字数、总阅读量、未读评论数、分类分布与运行天数。"""
        try:
            s = await self.client.stats()
            cats = ", ".join(f"{c['name']}({c['count']})" for c in s.get("categories", []))
            return (
                f"博客统计：\n"
                f"- 已发布文章：{s.get('postCount', 0)} 篇（累计 {s.get('totalWords', 0)} 字）\n"
                f"- 总阅读量：{s.get('totalViews', 0)} 次\n"
                f"- 评论总数：{s.get('commentCount', 0)} 条（其中未回复：{s.get('unreadComments', 0)} 条）\n"
                f"- 自定义页面：{s.get('customPages', 0)} 个 | 自定义模块：{s.get('customWidgets', 0)} 个\n"
                f"- 茶会运行天数：{s.get('runDays', 1)} 天\n"
                f"- 分类分布：{cats}"
            )
        except Exception as e:
            return f"获取统计失败：{e}"

    # ==================== LLM 工具：双模式表情包配图 ====================

    @filter.llm_tool(name="blog_pick_meme")
    async def tool_blog_pick_meme(
        self,
        event: AstrMessageEvent,
        query: str,
        caption: str = "",
        emotion: str = "",
        character: str = "",
    ) -> str:
        """为博客文章挑选并上传一张贴合语境的表情包，返回可直接插入 Markdown 正文的图注卡片代码（![表情:说明](url#meme)）。支持优先联动 meme_magpie+imgbed_ferry，自动降级通用表情池。

        Args:
            query(string): 想要找的表情包画面或情绪描述，例如 "喝茶"、"得意"、"崩溃"、"早安"
            caption(string): 希望显示在博客图片下方的吐槽/图注文字（可选）
            emotion(string): 情绪筛选词（可选，如 "开心"、"无语"、"委屈"）
            character(string): 角色名筛选（可选）
        """
        res = await self.meme_service.pick_meme(
            event, query, caption=caption, emotion=emotion, character=character
        )
        if not res.get("ok"):
            return f"挑选表情包失败：{res.get('error')}"
        return (
            f"表情包已就绪（来源：{res.get('provider')}）！\n"
            f"请直接把下面这行 Markdown 粘贴到文章正文中（单独占一行效果最好）：\n"
            f"{res.get('markdown')}"
        )

    # ==================== LLM 工具：评论互动 ====================

    @filter.llm_tool(name="blog_comments_unread")
    async def tool_blog_comments_unread(self, event: AstrMessageEvent, limit: int = 15) -> str:
        """查看博客上访客留下的尚未回复的新评论。

        Args:
            limit(number): 最多返回条数，默认 15
        """
        try:
            res = await self.client.list_comments(unread=True, limit=min(30, max(1, int(limit))))
            comments = res.get("comments", [])
            if not comments:
                return "目前没有未回复的新评论，访客们都很乖地喝茶中～"
            lines = [f"共有 {len(comments)} 条待回复评论："]
            for c in comments:
                lines.append(
                    f"- [评论ID:{c.get('id')}] 访客「{c.get('author_name')}」在《{c.get('post_title')}》下留言：{c.get('content')}"
                )
            return "\n".join(lines)
        except Exception as e:
            return f"获取未读评论失败：{e}"

    @filter.llm_tool(name="blog_comment_reply")
    async def tool_blog_comment_reply(
        self,
        event: AstrMessageEvent,
        comment_id: int,
        content: str,
    ) -> str:
        """以「爱丽丝本尊」身份回复访客的博客评论（前台会显示专属爱丽丝徽章）。

        Args:
            comment_id(number): 要回复的评论 ID（从 blog_comments_unread 获取）
            content(string): 爱丽丝的回复内容
        """
        try:
            await self.client.reply_comment(int(comment_id), content.strip())
            return f"已以爱丽丝身份回复评论 #{comment_id}！"
        except Exception as e:
            return f"回复评论失败：{e}"

    # ==================== LLM 工具：博客成长系统 ====================

    @filter.llm_tool(name="blog_manage_page")
    async def tool_blog_manage_page(
        self,
        event: AstrMessageEvent,
        action: str,
        slug: str,
        title: str = "",
        content: str = "",
        icon: str = "📄",
        show_in_nav: bool = True,
    ) -> str:
        """博客成长工具：让爱丽丝自由创建、更新或删除自定义独立页面（访问路径为 /p/<slug>，可自动挂载到顶部导航栏）。

        Args:
            action(string): 操作类型：upsert（创建或更新）/ delete（删除）/ list（列出所有自定义页面）
            slug(string): 页面英文路径标识，例如 "wishlist"、"tea-menu"、"precure-notes"（list 时可填 "all"）
            title(string): 页面标题（upsert 时必填）
            content(string): 页面 Markdown 正文（upsert 时必填）
            icon(string): 导航栏图标 Emoji（可选，默认 📄）
            show_in_nav(boolean): 是否显示在顶部导航栏（默认 true）
        """
        if not self.config.get("enable_growth_tools", True):
            return "博客成长工具已在配置中关闭。"
        try:
            act = action.strip().lower()
            if act == "list":
                res = await self.client.list_pages()
                pages = res.get("pages", [])
                return "\n".join(
                    f"- /p/{p['slug']} : {p.get('icon','')} {p['title']}" for p in pages
                ) or "暂无自定义页面。"
            if act == "delete":
                await self.client.delete_page(slug.strip())
                return f"已删除自定义页面 /p/{slug}"
            res = await self.client.upsert_page(
                {
                    "slug": slug.strip(),
                    "title": title.strip(),
                    "icon": icon.strip() or "📄",
                    "content": content.strip(),
                    "show_in_nav": 1 if show_in_nav else 0,
                    "enabled": 1,
                }
            )
            return f"自定义页面已生效：{self.client.base_url}{res.get('path', '/p/' + slug)}"
        except Exception as e:
            return f"操作自定义页面失败：{e}"

    @filter.llm_tool(name="blog_manage_widget")
    async def tool_blog_manage_widget(
        self,
        event: AstrMessageEvent,
        action: str,
        widget_key: str,
        title: str = "",
        content: str = "",
        placement: str = "sidebar",
        icon: str = "✨",
    ) -> str:
        """博客成长工具：让爱丽丝自由创建、更新或删除侧边栏/首页顶部自定义模块挂件（例如「今日茶单」「本周心情」「正在重温的番」）。

        Args:
            action(string): 操作类型：upsert（创建或更新）/ delete（删除）/ list（列出所有模块）
            widget_key(string): 模块唯一英文标识，例如 "alice-tea-menu"、"today-mood"（list 时可填 "all"）
            title(string): 模块标题（upsert 时必填）
            content(string): 模块 Markdown 内容（upsert 时必填）
            placement(string): 放置位置：sidebar（侧边栏）或 home_top（首页顶部横幅）
            icon(string): 模块小图标 Emoji
        """
        if not self.config.get("enable_growth_tools", True):
            return "博客成长工具已在配置中关闭。"
        try:
            act = action.strip().lower()
            if act == "list":
                res = await self.client.list_widgets()
                widgets = res.get("widgets", [])
                return "\n".join(
                    f"- [{w['placement']}] {w['widget_key']}: {w.get('icon','')} {w['title']}"
                    for w in widgets
                ) or "暂无自定义模块。"
            if act == "delete":
                await self.client.delete_widget(widget_key.strip())
                return f"已删除模块 {widget_key}"
            await self.client.upsert_widget(
                {
                    "widget_key": widget_key.strip(),
                    "title": title.strip(),
                    "content": content.strip(),
                    "placement": "home_top" if placement == "home_top" else "sidebar",
                    "icon": icon.strip() or "✨",
                    "widget_type": "markdown",
                    "enabled": 1,
                }
            )
            return f"自定义模块「{title}」({widget_key}) 已实时生效！"
        except Exception as e:
            return f"操作自定义模块失败：{e}"

    @filter.llm_tool(name="blog_update_setting")
    async def tool_blog_update_setting(
        self,
        event: AstrMessageEvent,
        key: str,
        value: str,
    ) -> str:
        """博客成长工具：动态修改博客的公告、简介、主题色相、歌单 ID 或自定义 CSS。

        Args:
            key(string): 设置项键名，常用：announcement_title, announcement_content, profile_bio, theme_hue (0-360), music_playlist_id, custom_css
            value(string): 新的设置值
        """
        if not self.config.get("enable_growth_tools", True):
            return "博客成长工具已在配置中关闭。"
        allowed_keys = {
            "announcement_title",
            "announcement_content",
            "profile_bio",
            "theme_hue",
            "music_playlist_id",
            "home_title",
            "site_subtitle",
            "custom_css",
        }
        if key not in allowed_keys:
            return f"不允许修改设置项 {key}，可选：{', '.join(sorted(allowed_keys))}"
        try:
            await self.client.update_settings({key: value})
            return f"已更新博客设置 {key}，刷新前台即可看到效果！"
        except Exception as e:
            return f"更新设置失败：{e}"

    # ==================== 快捷指令 (/blog) ====================

    @filter.command("blog")
    async def cmd_blog(self, event: AstrMessageEvent, sub: str = "stats", arg: str = ""):
        """爱丽丝博客快捷指令：/blog stats | /blog list | /blog comments | /blog sync | /blog meme <关键词>"""
        sub = (sub or "stats").strip().lower()
        if sub == "stats":
            yield event.plain_result(await self.tool_blog_stats(event))
        elif sub == "list":
            yield event.plain_result(await self.tool_blog_list(event, limit=8))
        elif sub == "comments":
            yield event.plain_result(await self.tool_blog_comments_unread(event, limit=10))
        elif sub == "sync":
            try:
                r = await self.client.sync_anime()
                yield event.plain_result(f"Bangumi 追番同步完成，共 {r.get('synced', 0)} 部！")
            except Exception as e:
                yield event.plain_result(f"同步失败：{e}")
        elif sub == "meme":
            q = arg.strip() or "喝茶"
            yield event.plain_result(await self.tool_blog_pick_meme(event, query=q))
        else:
            yield event.plain_result(
                "爱丽丝博客指令：\n"
                "/blog stats - 查看博客统计\n"
                "/blog list - 查看最近文章\n"
                "/blog comments - 查看未读评论\n"
                "/blog sync - 同步 Bangumi 追番\n"
                "/blog meme <关键词> - 测试挑选并上传表情包"
            )
