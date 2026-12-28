from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import aiohttp

# Show validation hints from this blog only. Proxy errors can contain internal details.
_FIELD_HINTS = frozenset(
    {
        "title 和 content 不能为空",
        "分类不能为空",
        "请求标识或文章地址无效",
        "请求标识已用于其他内容",
        "原稿已删除，请重新创建",
        "文章地址已存在",
        "生成文章地址失败，请稍后重试",
        "文章不存在",
        "标题、分类、正文不能为空",
        "稿件已在其他地方更新，请保留当前修改并重新加载后合并。",
        "原评论不存在",
        "回复内容不能为空",
        "原评论已删除",
        "评论已回复或不再可回复",
        "请填写有效的评论编号与 1 至 1500 字的回复",
        "slug(英文/数字) 与 title 不能为空",
        "widget_key 与 title 不能为空",
        "name 和 url 不能为空",
        "轮播图片请填写站内路径或完整的网址，每行一张。",
        "请先查看轮播列表，图片编号从 1 开始。",
        "请填写有效的 /assets/ 站内图片路径或完整的图片网址。",
        "每端最多可设置 40 张轮播图。",
        "请选择有效的轮播操作。",
        "请指定桌面端或手机端。",
        "修改前请先查看最新轮播列表。",
        "轮播已在其他地方修改。请重新加载该端列表，核对后再操作。",
    }
)


def _availability(status: int, data: Any) -> str:
    if status != 503 or not isinstance(data, dict):
        return ""
    code = data.get("code")
    if isinstance(code, str) and code in ("D1_READ_QUOTA", "D1_WRITE_QUOTA"):
        return code
    return "READ_ONLY" if data.get("readOnly") is True else ""


def _safe_detail(status: int, data: Any) -> str:
    reason = _availability(status, data)
    if reason == "READ_ONLY":
        return "博客暂时只读，请保留编辑内容，恢复后再提交。"
    if reason:
        action = "读取" if reason == "D1_READ_QUOTA" else "写入"
        now = datetime.now(timezone.utc)
        reset_date = (now + timedelta(days=1)).date().isoformat()
        return f"博客今日{action}额度已用完，预计于北京时间 {reset_date} 08:00 恢复。请保留未提交的修改。"
    detail = data.get("error") if isinstance(data, dict) else None
    if (
        status in (400, 404, 409, 422)
        and isinstance(detail, str)
        and detail in _FIELD_HINTS
    ):
        return detail
    return {
        400: "请检查提交的字段和格式。",
        401: "博客管理密钥无效，请检查插件配置。",
        403: "当前操作未获允许。",
        404: "没有找到对应的内容或博客接口。",
        409: "内容发生冲突，请保留当前输入并刷新后核对。",
        429: "请求过于频繁，请稍后再试。",
    }.get(status, "博客服务异常，请稍后重试。")


class BlogAPIError(RuntimeError):
    """博客 API 调用异常"""

    def __init__(self, message: str, status: int = 0, reason: str = ""):
        super().__init__(message)
        self.status = status
        self.reason = reason


class AliceBlogClient:
    """爱丽丝动态博客异步 REST 客户端 (/api/v1/*)"""

    def __init__(self, base_url: str, api_key: str, timeout: float = 25.0):
        self.base_url = (base_url or "").strip().rstrip("/")
        self.api_key = (api_key or "").strip()
        self.timeout = timeout
        self._session: aiohttp.ClientSession | None = None

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    def update_credentials(self, base_url: str, api_key: str) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        self.api_key = (api_key or "").strip()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        if not self.base_url:
            raise BlogAPIError("未配置博客地址 (blog_url)")
        if not self.api_key:
            raise BlogAPIError("未配置博客管理密钥 (api_key)")

        url = f"{self.base_url}/api/v1{path}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "AstrBot-AliceBlog-Plugin/2.2",
        }
        clean_params = {
            k: str(v) for k, v in (params or {}).items() if v is not None and v != ""
        }

        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(
                    total=self.timeout, connect=min(8, self.timeout)
                ),
                connector=aiohttp.TCPConnector(limit=12, ttl_dns_cache=120),
                cookie_jar=aiohttp.DummyCookieJar(),
            )
        try:
            async with self._session.request(
                method,
                url,
                headers=headers,
                params=clean_params,
                json=json_body,
                allow_redirects=False,
            ) as resp:
                try:
                    data = await resp.json(content_type=None)
                except (ValueError, UnicodeError) as exc:
                    raise BlogAPIError(
                        f"博客未返回 JSON（HTTP {resp.status}），请检查博客地址和服务状态。",
                        resp.status,
                    ) from exc
                if not 200 <= resp.status < 300:
                    raise BlogAPIError(
                        f"HTTP {resp.status} · {_safe_detail(resp.status, data)}",
                        resp.status,
                        _availability(resp.status, data),
                    )
                if not isinstance(data, dict):
                    raise BlogAPIError("博客返回了无法识别的数据格式。")
                return data
        except asyncio.TimeoutError as exc:
            raise BlogAPIError("博客请求超时，请先核对保存状态后再重试。", 504) from exc
        except aiohttp.ClientError as exc:
            raise BlogAPIError("无法连接到博客，请检查服务和网络。", 502) from exc

    # --- 基础状态 ---
    async def health(self) -> dict[str, Any]:
        return await self._request("GET", "/health")

    async def stats(self) -> dict[str, Any]:
        return await self._request("GET", "/stats")

    # --- 文章管理 ---
    async def list_posts(
        self,
        *,
        page: int = 1,
        limit: int = 15,
        category: str | None = None,
        tag: str | None = None,
        include_draft: bool = False,
        status: str = "",
        query: str = "",
    ) -> dict[str, Any]:
        return await self._request(
            "GET",
            "/posts",
            params={
                "page": page,
                "limit": limit,
                "category": category,
                "tag": tag,
                "include_draft": "1" if include_draft else "0",
                "q": query,
                "status": status,
            },
        )

    async def search_posts(self, query: str, limit: int = 15) -> dict[str, Any]:
        return await self._request(
            "GET", "/posts/search", params={"q": query, "limit": limit}
        )

    async def get_post(self, slug: str) -> dict[str, Any]:
        return await self._request("GET", f"/posts/{quote(slug, safe='')}")

    async def create_post(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/posts", json_body=payload)

    async def update_post(self, slug: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request(
            "PUT", f"/posts/{quote(slug, safe='')}", json_body=payload
        )

    async def delete_post(self, slug: str) -> dict[str, Any]:
        return await self._request("DELETE", f"/posts/{quote(slug, safe='')}")

    # --- 评论互动 ---
    async def list_comments(
        self, *, unread: bool = False, limit: int = 30, include_count: bool = False
    ) -> dict[str, Any]:
        return await self._request(
            "GET",
            "/comments",
            params={
                "unread": "1" if unread else "0",
                "limit": limit,
                "count": "1" if include_count else None,
            },
        )

    async def comment_inbox(self, after: int | None) -> dict[str, Any]:
        return await self._request(
            "GET", "/comments/inbox", params={"after": after, "limit": 20}
        )

    async def comment_context(self, comment_id: int, depth: int) -> dict[str, Any]:
        return await self._request(
            "GET", f"/comments/{comment_id}/context", params={"depth": depth}
        )

    async def reply_once(self, comment_id: int, content: str) -> dict[str, Any]:
        return await self._request(
            "POST", f"/comments/{comment_id}/reply-once", json_body={"content": content}
        )

    async def reply_comment(self, comment_id: int, content: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/comments/{comment_id}/reply",
            json_body={"content": content},
        )

    async def delete_comment(self, comment_id: int) -> dict[str, Any]:
        return await self._request("DELETE", f"/comments/{comment_id}")

    # --- 成长系统：自定义页面 / 模块 / 设置 / 友链 ---
    async def list_pages(self) -> dict[str, Any]:
        return await self._request("GET", "/pages")

    async def upsert_page(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/pages", json_body=payload)

    async def delete_page(self, slug: str) -> dict[str, Any]:
        return await self._request("DELETE", f"/pages/{quote(slug, safe='')}")

    async def list_widgets(self) -> dict[str, Any]:
        return await self._request("GET", "/widgets")

    async def upsert_widget(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/widgets", json_body=payload)

    async def delete_widget(self, widget_key: str) -> dict[str, Any]:
        return await self._request("DELETE", f"/widgets/{quote(widget_key, safe='')}")

    async def get_banners(self) -> dict[str, Any]:
        return await self._request("GET", "/banners")

    async def edit_banners(
        self, device: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if device not in ("desktop", "mobile"):
            raise BlogAPIError("请指定桌面端或手机端。", 400)
        return await self._request("PUT", f"/banners/{device}", json_body=payload)

    async def get_settings(self) -> dict[str, Any]:
        return await self._request("GET", "/settings")

    async def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("PUT", "/settings", json_body=payload)

    async def list_friends(self) -> dict[str, Any]:
        return await self._request("GET", "/friends")

    async def add_friend(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/friends", json_body=payload)

    async def delete_friend(self, friend_id: int) -> dict[str, Any]:
        return await self._request("DELETE", f"/friends/{friend_id}")

    async def sync_anime(self) -> dict[str, Any]:
        return await self._request("POST", "/anime/sync")
