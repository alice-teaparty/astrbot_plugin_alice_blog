"""New-comment worker for the blog. Model calls never hold the publication lock."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from astrbot.api import logger

from .blog_client import BlogAPIError
from .reply_policy import (
    HoldReply,
    ReplyError,
    ReplySettings,
    compose,
    identity,
    options,
)
from .reply_store import ReplyStore


def revision(settings: ReplySettings) -> str:
    return hashlib.sha256(
        json.dumps(asdict(settings), sort_keys=True).encode()
    ).hexdigest()[:20]


class AutoReply:
    def __init__(self, plugin: Any):
        self.plugin = plugin
        self.store = ReplyStore(plugin.group_archive.data_dir, plugin.client.base_url)
        self._init_lock = asyncio.Lock()
        self._gate = asyncio.Lock()
        self._poll = asyncio.Lock()
        self._preview = asyncio.Lock()
        self._wake = asyncio.Event()
        self._ready = False
        self._epoch = 0
        self._active = 0
        self._next = 0
        self._error = ""

    def settings(self) -> ReplySettings:
        return ReplySettings.read(self.plugin.config)

    async def _init(self) -> None:
        if not self._ready:
            async with self._init_lock:
                if not self._ready:
                    await asyncio.to_thread(self.store.init)
                    self._ready = True

    async def status(self, *, choices: bool = True) -> dict:
        await self._init()
        config = self.settings()
        state = await asyncio.to_thread(self.store.report)
        state.update(
            active=self._active,
            next_check=self._next,
            error=self._error or state["error"],
        )
        result = {
            "settings": asdict(config),
            "state": state,
            "revision": revision(config),
        }
        if choices:
            result["choices"] = await options(self.plugin.context)
        return result

    async def _read_inbox(self, after: int | None) -> tuple[int, list[int]]:
        data = await self.plugin.client.comment_inbox(after)
        cursor = data.get("cursor")
        ids = data.get("ids")
        if (
            type(cursor) is not int
            or cursor < (after or 0)
            or not isinstance(ids, list)
            or len(ids) > 40
            or (after is None and ids)
            or not all(type(i) is int and (after or 0) < i <= cursor for i in ids)
        ):
            raise ReplyError("评论增量接口异常，请检查博客版本。")
        return cursor, ids

    async def _transition(
        self, current: dict, target: ReplySettings, save: Callable | None = None
    ) -> None:
        baseline = None
        changed = target.mode != current["mode"]
        if target.mode != "off" and (
            current["cursor"] is None
            or current["mode"] == "off"
            or (changed and target.mode == "auto")
        ):
            baseline, _ = await self._read_inbox(None)
        original = self.settings()
        if save:
            save(target.config())
        try:
            if changed or baseline is not None:
                await asyncio.to_thread(self.store.switch, target.mode, baseline)
        except (sqlite3.Error, OSError):
            if save:
                save(original.config())
            raise
        self._epoch += 1
        self._error = ""

    async def configure(self, body: dict, save: Callable) -> dict:
        if not isinstance(body, dict) or not isinstance(body.get("settings"), dict):
            raise ReplyError("需要回信设置。")
        await self._init()
        async with self._gate:
            current = self.settings()
            if body.get("revision") != revision(current):
                raise ReplyError("配置已在别处修改，请刷新后再核对。")
            target = ReplySettings.read(self.plugin.config, body["settings"])
            if (
                target.mode == "auto"
                and current.mode != "auto"
                and body.get("confirm_publish") is not True
            ):
                raise ReplyError("自动发布会公开回复真实留言，请先确认。")
            if target.mode != "off":
                await identity(self.plugin.context, target)
            state = await asyncio.to_thread(self.store.state)
            await self._transition(state, target, save)
            self._wake.set()
        return await self.status()

    async def preview(self, body: dict) -> dict:
        if not isinstance(body, dict) or not isinstance(body.get("settings", {}), dict):
            raise ReplyError("请检查试写设置。")
        text = body.get("content", "")
        if not isinstance(text, str) or not text.strip() or len(text) > 1500:
            raise ReplyError("请提供 1 至 1500 字的模拟留言。")
        settings = ReplySettings.read(self.plugin.config, body.get("settings"))
        if self._preview.locked():
            raise ReplyError("正在试写，请稍候。")
        async with self._preview:
            item = {
                "author_name": "茶会访客",
                "content": text.strip(),
                "post_title": "茶会手记",
                "history": [],
            }
            if settings.skip(item):
                raise HoldReply("模拟留言命中跳过词。")
            return {
                "content": await compose(self.plugin.context, item, settings),
                "published": False,
            }

    async def label_comments(self, items: list[dict]) -> None:
        """Distinguish older or skipped comments from items queued for generation."""
        await self._init()
        candidates = [
            c
            for c in items
            if not c.get("is_admin")
            and not c.get("replied_by_alice")
            and c.get("status") == "approved"
        ]
        labels = await asyncio.to_thread(
            self.store.phases, [c["id"] for c in candidates]
        )
        for c in candidates:
            c["reply_phase"] = labels[c["id"]]

    async def drafts(self, before: int) -> list[dict]:
        await self._init()
        return await asyncio.to_thread(self.store.drafts, before)

    async def draft_detail(self, cid: int) -> dict:
        item = await self.plugin.client.comment_context(cid, 0)
        return {
            k: item.get(k)
            for k in ("id", "author_name", "content", "post_title", "post_slug")
        }

    async def manual(self, cid: int, content: str, *, follow_up: bool = False) -> dict:
        if cid <= 0 or not content.strip() or len(content) > 1500:
            raise ReplyError("请填写有效的评论编号与 1 至 1500 字的回复。")
        await self._init()
        async with self._gate:
            try:
                if follow_up:
                    data = await self.plugin.client.reply_comment(cid, content)
                else:
                    data = await self.plugin.client.reply_once(cid, content)
            except BlogAPIError as exc:
                if exc.status == 409:
                    await asyncio.to_thread(
                        self.store.handled, cid, "held", "已处理或不再可回复。"
                    )
                raise
            await asyncio.to_thread(self.store.handled, cid, "manual", "已手动回复。")
            return data

    async def dismiss(self, cid: int) -> None:
        if cid <= 0:
            raise ReplyError("无效的评论编号。")
        await self._init()
        async with self._gate:
            await asyncio.to_thread(self.store.handled, cid, "held", "已手动跳过。")

    def _valid(self, epoch: int, settings: ReplySettings) -> bool:
        return (
            not self.plugin._closed
            and self._epoch == epoch
            and self.settings() == settings
        )

    async def _process(self, cid: int, settings: ReplySettings, epoch: int) -> bool:
        job = await asyncio.to_thread(self.store.pending, cid)
        if not job or not self._valid(epoch, settings):
            return True
        # A lost acknowledgement is retried with the same text, only after
        # the server has confirmed the parent is still unread and public.
        text = job["draft"]
        try:
            item = await self.plugin.client.comment_context(cid, settings.depth)
            if item.get("id") != cid or not isinstance(item.get("content"), str):
                raise ReplyError("评论内容无法识别。")
            if settings.skip(item):
                raise HoldReply("命中跳过词。")
            if not text:
                if not self._valid(epoch, settings):
                    return True
                if not await asyncio.to_thread(self.store.reserve, settings.daily):
                    return False
                text = await compose(self.plugin.context, item, settings)
            async with self._gate:
                if not self._valid(epoch, settings) or not await asyncio.to_thread(
                    self.store.pending, cid
                ):
                    return True
                if (
                    settings.mode == "draft"
                    or not job["publish"]
                    or len(text) > settings.length
                ):
                    await asyncio.to_thread(
                        self.store.finish, cid, "draft", "等待确认。", text
                    )
                else:
                    if not await asyncio.to_thread(self.store.stage, cid, text):
                        return True
                    result = await self.plugin.client.reply_once(cid, text)
                    if result.get("ok") is not True:
                        raise ReplyError("未收到发布确认。")
                    await asyncio.to_thread(
                        self.store.finish, cid, "sent", "已自动发布。"
                    )
                    logger.info("[alice_blog] 自动回信已发布，评论 #%s", cid)
        except HoldReply as exc:
            await asyncio.to_thread(self.store.finish, cid, "held", str(exc))
        except BlogAPIError as exc:
            if exc.status == 409:
                await asyncio.to_thread(
                    self.store.finish, cid, "held", "评论已处理、未公开或已关闭。"
                )
            elif exc.reason or exc.status in (401, 403, 404, 429, 503):
                if text:
                    await asyncio.to_thread(
                        self.store.retry, cid, "博客暂时不可用，等待再次核对。", text
                    )
                raise
            else:
                await asyncio.to_thread(
                    self.store.retry, cid, "博客暂未确认，稍后核对状态。", text
                )
        except ReplyError as exc:
            await asyncio.to_thread(self.store.retry, cid, str(exc), text)
        return True

    async def tick(self) -> None:
        """At most one range query when idle. Cursor and jobs commit together."""
        if self._poll.locked() or self.plugin._closed:
            return
        async with self._poll:
            await self._init()
            self._error = ""
            async with self._gate:
                config = self.settings()
                state = await asyncio.to_thread(self.store.report)
                if state["mode"] != config.mode or (
                    config.mode != "off" and state["cursor"] is None
                ):
                    await self._transition(state, config)
                    return
                if config.mode == "off" or state["retry_at"] > time.time():
                    return
                epoch = self._epoch
            # A staged message already paid for generation. It can still be
            # reconciled without fetching new work or calling the model again.
            exhausted = state["used"] >= config.daily
            if not exhausted and state["counts"].get("queued", 0) < 100:
                cursor, ids = await self._read_inbox(state["cursor"])
                async with self._gate:
                    if not self._valid(epoch, config):
                        return
                    await asyncio.to_thread(
                        self.store.enqueue, cursor, ids, config.mode == "auto"
                    )
            for cid in await asyncio.to_thread(
                self.store.ready, config.batch, exhausted
            ):
                if not self._valid(epoch, config):
                    break
                self._active = cid
                try:
                    if not await self._process(cid, config, epoch):
                        break
                finally:
                    self._active = 0

    async def run(self) -> None:
        while not self.plugin._closed:
            self._wake.clear()
            wait = 300
            try:
                config = self.settings()
                wait = config.interval * 60 if config.mode != "off" else None
                await self.tick()
                state = await asyncio.to_thread(self.store.state)
                if wait is not None and state["retry_at"] > time.time():
                    wait = max(wait, state["retry_at"] - int(time.time()))
            except Exception as exc:  # noqa: BLE001 - keep the long-running worker alive across provider failures
                # No response bodies, provider exceptions or visitor data in the log.
                self._error = (
                    str(exc)
                    if isinstance(exc, (ReplyError, BlogAPIError))
                    else "巡查暂时失败，请检查本地存储与服务状态。"
                )
                logger.warning("[alice_blog] 回信巡查暂停：%s", type(exc).__name__)
                wait = max(wait or 300, 300)
                if isinstance(exc, BlogAPIError) and exc.reason in (
                    "D1_READ_QUOTA",
                    "D1_WRITE_QUOTA",
                ):
                    wait = 86400 - int(time.time()) % 86400 + 60
                if self._ready:
                    try:
                        await asyncio.to_thread(
                            self.store.pause, int(time.time()) + wait, self._error
                        )
                    except (OSError, sqlite3.Error):
                        logger.warning("[alice_blog] 未能保存回信重试时间。")
            self._next = int(time.time()) + wait if wait else 0
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=wait)
            except asyncio.TimeoutError:
                pass
