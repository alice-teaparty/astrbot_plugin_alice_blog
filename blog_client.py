from __future__ import annotations

from typing import Any
import aiohttp


class BlogAPIError(RuntimeError):
    """博客 API 调用异常"""


class AliceBlogClient:
    """爱丽丝动态博客异步 REST 客户端 (/api/v1/*)"""

    def __init__(self, base_url: str, api_key: str, timeout: float = 25.0):
        self.base_url = (base_url or "").strip().rstrip("/")
        self.api_key = (api_key or "").strip()
        self.timeout = timeout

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
            "User-Agent": "AstrBot-AliceBlog-Plugin/1.0",
        }
        clean_params = {k: str(v) for k, v in (params or {}).items() if v is not None and v != ""}

        client_timeout = aiohttp.ClientTimeout(total=self.timeout)
        async with aiohttp.ClientSession(timeout=client_timeout) as session:
            async with session.request(
                method, url, headers=headers, params=clean_params, json=json_body
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    err = data.get("error") if isinstance(data, dict) else str(data)
                    raise BlogAPIError(f"HTTP {resp.status}: {err}")
                return data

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
            },
        )

    async def search_posts(self, query: str, limit: int = 15) -> dict[str, Any]:
        return await self._request("GET", "/posts/search", params={"q": query, "limit": limit})

    async def get_post(self, slug: str) -> dict[str, Any]:
        return await self._request("GET", f"/posts/{slug}")

    async def create_post(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/posts", json_body=payload)

    async def update_post(self, slug: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("PUT", f"/posts/{slug}", json_body=payload)

    async def delete_post(self, slug: str) -> dict[str, Any]:
        return await self._request("DELETE", f"/posts/{slug}")

    # --- 评论互动 ---
    async def list_comments(self, *, unread: bool = False, limit: int = 30) -> dict[str, Any]:
        return await self._request(
            "GET",
            "/comments",
            params={"unread": "1" if unread else "0", "limit": limit},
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
        return await self._request("DELETE", f"/pages/{slug}")

    async def list_widgets(self) -> dict[str, Any]:
        return await self._request("GET", "/widgets")

    async def upsert_widget(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/widgets", json_body=payload)

    async def delete_widget(self, widget_key: str) -> dict[str, Any]:
        return await self._request("DELETE", f"/widgets/{widget_key}")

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
