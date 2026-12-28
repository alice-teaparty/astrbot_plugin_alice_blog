"""Run after starting the blog's tests/fixture.mjs --serve. Never contacts a group."""

from __future__ import annotations

import asyncio
import base64
import inspect
import io
import re
import time
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fixture import PLUGIN, ROOT, Group, TestFerry, create_plugin
from PIL import Image

# isort: split
from astrbot_plugin_alice_blog.blog_client import BlogAPIError, _safe_detail
from astrbot_plugin_alice_blog.delivery import DeliveryLog, targets
from astrbot_plugin_alice_blog.group_archive import GroupArchiveStore
from quart import Quart


class Workflow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.plugin = create_plugin()
        store = GroupArchiveStore(ROOT / uuid4().hex)
        self.plugin.group_archive = store
        self.plugin.deliveries = DeliveryLog(store.data_dir)
        self.addAsyncCleanup(self.plugin.terminate)
        self.client = self.plugin.client
        self.config = self.plugin.config
        self.host = self.plugin.context
        self.a = Group("111", "客人带来了蛋糕。")
        self.b = Group("222", "另一个群聊。")
        self.store = store
        self.config.update(
            notify_groups="111,local:GroupMessage:111",
            optional_notify_groups="111,222,333",
        )
        for event in (self.a, self.b):
            await self.plugin.on_group_message_archive(event)

    async def test_disabled_tools(self):
        self.config["enable_llm_tools"] = False
        count = 0
        for name, fn in inspect.getmembers(self.plugin, inspect.ismethod):
            if not name.startswith("tool_blog_"):
                continue
            count += 1
            params = {
                k: self.a if k == "event" else ""
                for k, v in inspect.signature(fn).parameters.items()
                if v.default is inspect.Parameter.empty
            }
            self.assertIn("已在配置中关闭", await fn(**params), name)
        self.assertEqual(count, 19)
        self.assertFalse(self.host.sent)

    async def test_carousel_tool_permissions_and_versions(self):
        fn = self.plugin.tool_blog_manage_banner
        self.config["enable_growth_tools"] = False
        self.assertIn("关闭", await fn(self.a, "list"))
        self.config["enable_growth_tools"] = True
        initial = await self.client.get_banners()
        desktop = initial["desktop"]
        listing = await fn(self.a, "list")
        self.assertIn("手机轮播", listing)
        self.assertIn("桌面轮播", listing)
        self.assertIn(
            "管理员", await fn(self.a, "delete", "desktop", desktop["version"], 1)
        )
        self.a.admin = True
        self.assertIn("list", await fn(self.a, "delete", "desktop", index=1))
        self.assertIn("版本", (fn.__doc__ or ""))
        self.assertIn(
            "1 开始", await fn(self.a, "delete", "desktop", desktop["version"], -1)
        )
        self.assertIn("明确", await fn(self.a, "reset", "all", desktop["version"]))
        self.assertIn("明确", await fn(self.a, "save", "mobile", "v"))
        self.assertEqual(await self.client.get_banners(), initial)
        self.assertFalse(self.host.sent)

    async def test_carousel_tool_and_webui_share_state(self):
        fn = self.plugin.tool_blog_manage_banner
        self.a.admin = True
        initial = await self.client.get_banners()
        original = initial["desktop"]
        device = "mobile"
        before = initial[device]
        version = before["version"]
        app = Quart(__name__)
        web = self.plugin.web_api

        async def change(action, **fields):
            nonlocal version
            response = await fn(self.a, action, device, version, **fields)
            self.assertIn("已完成", response)
            self.assertNotIn("test_query", response)
            version = re.search(r"version=([0-9a-f]+)", response)[1]
            current = await self.client.get_banners()
            self.assertEqual(current["desktop"], original)
            self.assertEqual(current[device]["version"], version)
            return current[device]["items"]

        async def save(v, items):
            async with app.test_request_context(
                "/banners/save",
                method="POST",
                json={"device": device, "version": v, "items": items},
            ):
                return await app.make_response(await web.save_banners())

        try:
            added = await change(
                "add", url="https://example.org/alice.png?test_query=first"
            )
            self.assertEqual(len(added), len(before["items"]) + 1)
            response = await save(before["version"], [])
            self.assertEqual(response.status_code, 409)
            moved = await change("move", index=len(added), to=1)
            self.assertEqual(moved[0], added[-1])
            new = await change("replace", index=1, url="/assets/banner-d3.webp")
            self.assertEqual(new[0], "/assets/banner-d3.webp")
            self.assertEqual(await change("delete", index=1), before["items"])
            self.assertEqual((await save(version, [])).status_code, 200)
            self.assertIn("其他地方", await fn(self.a, "delete", device, version, 1))
            async with app.test_request_context("/banners"):
                data = await (await web.get_banners()).get_json()
                version = data["data"][device]["version"]
                self.assertEqual(data["data"][device]["items"], [])
                self.assertNotIn("api_key", data["data"])
            self.assertEqual(await change("reset"), before["defaults"])
            self.assertFalse(self.host.sent)
        finally:
            current = (await self.client.get_banners())[device]
            self.assertEqual(
                (await save(current["version"], before["items"])).status_code, 200
            )

    async def test_dashboard_upload_reencodes_and_removes_temporary_image(self):
        app = Quart(__name__)
        web = self.plugin.web_api

        async def upload(payload):
            async with app.test_request_context(
                "/banners/upload", method="POST", json={"data": payload}
            ):
                return await app.make_response(await web.upload_banner())

        encoded = base64.b64encode((PLUGIN / "logo.png").read_bytes()).decode()
        self.assertEqual((await upload(encoded)).status_code, 503)
        self.host.ferry = TestFerry()
        for payload in ["", "not base64", "bWlzc2luZw=="]:
            self.assertEqual((await upload(payload)).status_code, 400)
        self.assertFalse(self.host.ferry.saved)
        result = await upload(encoded)
        self.assertEqual(result.status_code, 200)
        self.assertTrue((await result.get_json())["data"]["url"].endswith("?fixture"))
        source, asset, blob, options = self.host.ferry.saved[-1]
        self.assertFalse(source.is_admin())
        self.assertEqual(options["folder"], "alice-blog/banners")
        self.assertFalse(asset._file_path.exists())
        self.assertEqual(asset.mime, "image/webp")
        with Image.open(io.BytesIO(blob)) as img:
            self.assertEqual(img.format, "WEBP")
            self.assertFalse(img.getexif())
        self.host.ferry.ok = False
        self.assertEqual((await upload(encoded)).status_code, 502)
        self.assertFalse(self.host.ferry.saved[-1][1]._file_path.exists())
        self.assertFalse(self.host.sent)

    async def test_groups_and_image_visibility(self):
        rows = []
        for platform, gid in [("local", "111"), ("foreign", "111"), ("local", "222")]:
            rows += await self.store.record_group_event(
                Group(gid, "[QQ component|QQ图片]", True, platform)
            )
        self.assertEqual(len(set(rows)), 3)
        self.assertEqual(len(self.store.get_recap()["images"]), 3)
        self.assertIn(
            "客人带来了蛋糕", self.store.get_image_record(rows[0])["context_text"]
        )
        self.assertNotIn(
            "客人带来了蛋糕", self.store.get_image_record(rows[1])["context_text"]
        )
        await asyncio.gather(
            *[self.plugin._describe_group_image_safe(rows[0]) for _ in range(4)]
        )
        self.assertEqual(self.host.calls, 1)
        text = await self.plugin.tool_blog_group_recap(self.a)
        for item in (rows[0], "月下的一枚金色怀表", "客人带来了蛋糕"):
            self.assertIn(item, text)
        for item in ("QQ component", "另一个群聊", rows[1], rows[2], "群111"):
            self.assertNotIn(item, text)
        self.assertTrue(
            any(
                row["vision_caption"]
                for row in self.store.get_summary_stats()["recent_images"]
            )
        )
        cron = Group()
        cron.unified_msg_origin = self.a.unified_msg_origin
        self.assertEqual(text, await self.plugin.tool_blog_group_recap(cron))
        self.assertNotIn(
            "客人", await self.plugin.tool_blog_group_recap(Group(), group_id="111")
        )
        for source in (self.b, Group(), Group("111", platform="foreign")):
            for fn in (
                self.plugin.tool_blog_upload_group_image,
                self.plugin.tool_blog_inspect_group_image,
            ):
                self.assertIn("拒绝", await fn(source, rows[0]))

    async def test_targets(self):
        a, b = self.a.unified_msg_origin, self.b.unified_msg_origin
        resolve = self.plugin._resolve_publish_push_targets
        self.assertEqual(resolve(self.a), [a])
        self.assertEqual(resolve(self.b), [a, b])
        self.assertEqual(resolve(self.b, push_to_group=False), [a])
        self.assertEqual(
            resolve(self.b, target_group="999"), [a, "default:GroupMessage:999"]
        )
        self.assertEqual(resolve(None, target_group="222"), [a, b])
        alt = "other:GroupMessage:111"
        self.assertEqual(
            targets(["111", a, alt, a], self.store.resolve_umo_for_group), [a, alt]
        )

    async def test_automatic_and_explicit_are_independent(self):
        a, b = self.a.unified_msg_origin, self.b.unified_msg_origin
        self.config.update(notify_groups="111," + a, optional_notify_groups="")
        for auto, push, target, expected in [
            (True, False, "222", [a]),
            (True, True, "", [a]),
            (False, True, "222", [b]),
            (False, False, "222", []),
            (True, True, "222", [a, b]),
            (True, True, "111", [a]),
            (True, True, a, [a]),
        ]:
            with self.subTest(auto=auto, push=push, target=target):
                self.host.sent.clear()
                self.config["auto_push_on_publish"] = auto
                await self.plugin.tool_blog_publish(
                    None, uuid4().hex, "测试", push_to_group=push, target_group=target
                )
                self.assertEqual(self.host.sent, expected)
        # An explicit target on a different adapter must not replace a listed group.
        self.config.update(notify_groups="111")
        other = "other:GroupMessage:111"
        self.assertEqual(
            self.plugin._resolve_publish_push_targets(None, target_group=other),
            [a, other],
        )
        self.host.sent.clear()
        self.host.reject.add(a)
        result = await self.plugin.tool_blog_publish(
            None, uuid4().hex, "测试", target_group=b
        )
        self.assertIn("部分失败", result)
        self.assertIn("指定群通知已提交", result)
        self.assertEqual(self.host.sent, [a, b])

    async def test_explicit_publish_outside_optional_groups(self):
        publish = self.plugin.tool_blog_publish
        a, b = self.a.unified_msg_origin, self.b.unified_msg_origin
        self.config["optional_notify_groups"] = ""
        args = {
            "title": "指定群 " + uuid4().hex,
            "content": "仅本地",
            "push_to_group": True,
            "target_group": "222",
            "push_intro": "通知内容",
        }
        with patch.object(
            self.client, "create_post", wraps=self.client.create_post
        ) as create:
            note = await publish(self.a, **args)
            payload = create.await_args.args[0]
            self.assertFalse(
                {"push_to_group", "push_intro", "target_group"} & payload.keys()
            )
        self.assertEqual(self.host.sent, [a, b])
        self.assertIn("指定群通知已提交", note)
        self.assertNotIn(a, note)
        again = await publish(None, **args)
        self.assertIn("本次未重复推送", again)
        self.assertEqual(self.host.sent, [a, b])
        self.config.update(notify_groups="", optional_notify_groups="111,333")
        args["title"] += " 定时任务"
        self.host.reject.add(b)
        failed = await publish(None, **args)
        self.assertIn("发布成功", failed)
        self.assertIn("指定群推送失败", failed)
        self.assertEqual(self.host.sent, [a, b, b])
        self.host.reject.clear()
        self.assertIn("指定群通知已提交", await publish(self.a, **args))
        self.assertEqual(self.host.sent, [a, b, b, b])

    async def test_publish_target_switches_and_validation(self):
        self.config.update(notify_groups="", optional_notify_groups="")
        publish = self.plugin.tool_blog_publish
        b = self.b.unified_msg_origin
        with patch.object(self.client, "create_post", new_callable=AsyncMock) as create:
            for target in (
                "111,222",
                "111，222",
                "local:FriendMessage:123",
                "111 222",
                "-1",
                ["222"],
            ):
                note = await publish(self.a, "无效请求", "仅本地", target_group=target)
                self.assertIn("target_group", note)
            self.assertIn(
                "push_to_group",
                await publish(self.a, "测试", "仅本地", push_to_group="bad"),
            )
            create.assert_not_called()
        for push in (False, "false"):
            await publish(
                self.a, uuid4().hex, "仅本地", push_to_group=push, target_group="222"
            )
        await publish(self.b, uuid4().hex, "仅本地")
        self.config.update(
            auto_push_on_publish=False,
            notify_groups="111",
            optional_notify_groups="111",
        )
        await publish(self.a, uuid4().hex, "仅本地")
        self.assertFalse(self.host.sent)
        note = await publish(self.a, uuid4().hex, "仅本地", target_group=b)
        self.assertIn("指定群通知已提交", note)
        self.assertEqual(self.host.sent, [b])
        self.host.sent.clear()
        self.config.update(auto_push_on_publish=True, notify_groups="222," + b)
        await publish(self.a, uuid4().hex, "仅本地", target_group=" 222 ")
        self.assertEqual(self.host.sent, [b])
        self.config.update(
            optional_notify_groups="other:GroupMessage:555", notify_groups=""
        )
        await publish(None, uuid4().hex, "仅本地", target_group=555)
        self.assertEqual(self.host.sent[-1], "other:GroupMessage:555")

    async def test_editor_push_options_are_local(self):
        app = Quart("local-only")
        self.config.update(notify_groups="", optional_notify_groups="")
        body = {
            "title": uuid4().hex,
            "content": "仅本地",
            "push_to_group": True,
            "target_group": "222",
            "push_intro": "自定义开场",
        }
        with patch.object(
            self.client, "create_post", wraps=self.client.create_post
        ) as create:
            async with app.test_request_context("/fixture", method="POST", json=body):
                response = await app.make_response(
                    await self.plugin.web_api.save_post()
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn(
                    "指定群通知已提交",
                    (await response.get_json())["data"]["delivery"]["target_note"],
                )
            self.assertFalse(
                {"target_group", "push_to_group", "push_intro"}
                & create.await_args.args[0].keys()
            )
        self.assertEqual(self.host.sent, [self.b.unified_msg_origin])
        async with app.test_request_context(
            "/fixture", method="POST", json={**body, "target_group": "111,222"}
        ):
            response = await app.make_response(await self.plugin.web_api.save_post())
            self.assertEqual(response.status_code, 400)
        self.assertEqual(len(self.host.sent), 1)

    async def test_idempotent_publish_and_retry(self):
        a, b = self.a.unified_msg_origin, self.b.unified_msg_origin
        self.host.reject = {b}
        payload = {
            "title": "茶会发布联调 " + uuid4().hex,
            "content": "![点心](https://example.invalid/1.webp#meme)\n![茶壶](https://example.invalid/2.webp)",
            "category": "扩展分类",
            "request_id": uuid4().hex,
        }
        first = await self.plugin.save_post(payload, event=self.b)
        self.assertEqual(first["delivery"]["sent"], [a])
        self.assertEqual(first["delivery"]["failed"][0]["target"], b)
        self.assertEqual(self.plugin.deliveries.failed(first["url"]), [b])
        self.host.reject.clear()
        self.plugin.deliveries = DeliveryLog(self.store.data_dir)
        other = await self.plugin.save_post(payload, event=self.b)
        self.assertTrue(other["duplicate"])
        self.assertEqual(first["slug"], other["slug"])
        self.assertEqual(other["delivery"]["unchanged"], [a])
        self.assertEqual(other["delivery"]["sent"], [b])
        self.assertEqual(self.host.sent, [a, b, b])
        self.assertFalse(self.plugin.deliveries.recent_failures())
        saved = await self.client.get_post(first["slug"])
        self.assertEqual(saved["category"], "扩展分类")
        self.assertTrue(saved["cover_image"].endswith("/2.webp"))
        with self.assertRaises(BlogAPIError) as conflict:
            await self.plugin.save_post({**payload, "content": "different"})
        self.assertEqual(conflict.exception.status, 409)

    async def test_concurrent_publication(self):
        body = {"title": "同时提交 " + uuid4().hex, "content": "会客室"}
        result = await asyncio.gather(*(self.plugin.save_post(body) for _ in range(4)))
        self.assertEqual(len({r["slug"] for r in result}), 1)
        self.assertEqual(len(self.host.sent), 1)

    async def test_failed_publish_notification(self):
        self.host.reject = {self.a.unified_msg_origin}
        result = await self.plugin.tool_blog_publish(
            self.a, "通知联调 " + uuid4().hex, "测试用的外部联动"
        )
        self.assertIn("发布成功", result)
        self.assertIn("全部失败", result)
        self.assertNotIn(self.a.unified_msg_origin, result)
        self.assertEqual(len(self.host.sent), 1)

    async def test_config_writes_are_all_or_nothing(self):
        app = Quart("offline")
        web = self.plugin.web_api
        before = self.config.copy()
        for fn, body in [
            (
                web.save_recap_config,
                {"notify_groups": "222", "recap_default_messages": -1},
            ),
            (
                web.save_recap_config,
                {"notify_groups": "222", "auto_push_on_publish": "false"},
            ),
            (web.save_recap_config, {"recap_default_messages": 1.5}),
            (web.save_meme_config, {"mode": "disabled", "pool": [None]}),
            (
                web.save_meme_config,
                {
                    "mode": "auto",
                    "pool": [{"url": "https://example.org/image", "tags": "oops"}],
                },
            ),
        ]:
            async with app.test_request_context("/fixture", method="POST", json=body):
                r = await app.make_response(await fn())
                self.assertEqual(r.status_code, 400)
                self.assertEqual(self.config, before)

        class ReadOnlyConfig(dict):
            def save_config(self):
                raise OSError("cannot write")

        self.plugin.config = ReadOnlyConfig(self.config)
        with self.assertRaises(OSError):
            web._apply_config({"notify_groups": "222", "added": 42})
        self.assertEqual(self.plugin.config, before)
        self.plugin.config = self.config
        async with app.test_request_context(
            "/fixture",
            method="POST",
            json={"notify_groups": "222", "auto_push_on_publish": False},
        ):
            r = await app.make_response(await web.save_recap_config())
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.config["notify_groups"], "222")
            self.assertFalse(self.config["auto_push_on_publish"])

    async def test_draft_web_api(self):
        app = Quart("offline")
        web = self.plugin.web_api

        async def post(fn, body, status=200):
            async with app.test_request_context("/fixture", method="POST", json=body):
                r = await app.make_response(await fn())
                d = await r.get_json()
                self.assertEqual(r.status_code, status, d)
                return d.get("data")

        body = {
            "title": "编辑器联调 " + uuid4().hex,
            "content": "草稿内容",
            "category": "此前的第七个分类",
            "draft": True,
        }
        draft = await post(web.save_post, body)
        slug = draft["slug"]
        await post(web.broadcast_post, {"slug": slug}, 409)
        self.assertIn("草稿", await self.plugin.tool_blog_broadcast_post(self.a, slug))
        self.assertFalse(self.host.sent)
        data = await self.client.get_post(slug)
        update = {
            "orig_slug": slug,
            "draft": False,
            "expected_updated_at": data["updated_at"],
        }
        live = await post(web.save_post, update)
        self.assertTrue(live["published"])
        self.assertEqual(len(self.host.sent), 1)
        await post(web.save_post, update, 409)
        refreshed = await post(
            web.save_post,
            {
                "orig_slug": slug,
                "title": "更新了标题",
                "expected_updated_at": live["updated_at"],
            },
        )
        self.assertFalse(refreshed["published"])
        self.assertNotIn("delivery", refreshed)
        self.assertEqual(len(self.host.sent), 1)
        self.assertEqual(
            (await self.client.get_post(slug))["category"], body["category"]
        )
        async with app.test_request_context("/overview"):
            response = await web.overview()
            d = (await response.get_json())["data"]
            self.assertTrue(d["connected"])
            self.assertIn(body["category"], d["categories"])

    async def test_default_category_and_redaction(self):
        self.config.update(default_category="旅行日记", auto_push_on_publish=False)
        title = "默认分类测试 " + uuid4().hex
        result = await self.plugin.tool_blog_publish(self.a, title, "离线验证")
        self.assertIn("发布成功", result)
        self.assertFalse(self.host.sent)
        self.assertEqual(
            (await self.client.list_posts(query=title))["posts"][0]["category"],
            "旅行日记",
        )
        for status in (400, 401, 403, 404, 409, 422, 429, 502):
            for detail in ("internal diagnostic", ["internal diagnostic"], None):
                self.assertNotIn("internal", _safe_detail(status, {"error": detail}))
        self.assertEqual(
            _safe_detail(409, {"error": "文章地址已存在"}), "文章地址已存在"
        )

    async def test_quota_and_read_only_hints(self):
        from unittest.mock import AsyncMock, patch

        from astrbot_plugin_alice_blog.blog_client import _availability

        for data, word in (
            ({"code": "D1_READ_QUOTA"}, "读取"),
            ({"code": "D1_WRITE_QUOTA"}, "写入"),
            ({"readOnly": True}, "只读"),
        ):
            data.update(error="private response", retryAt="private timestamp")
            message = _safe_detail(503, data)
            self.assertIn(word, message)
            self.assertNotIn("private", message)
            error = BlogAPIError(message, 503, _availability(503, data))
            app = Quart("offline")
            async with app.test_request_context("/overview"):
                with (
                    patch.object(self.client, "health", AsyncMock(return_value={})),
                    patch.object(self.client, "stats", AsyncMock(side_effect=error)),
                ):
                    response = await self.plugin.web_api.overview()
                    overview = (await response.get_json())["data"]
                    self.assertFalse(overview["connected"])
                    self.assertEqual(overview["availability"], error.reason)
                    self.assertIn("recap", overview)
                    self.assertIn("meme", overview)
        self.assertEqual(_availability(503, {"code": ["unknown"]}), "")
        self.assertEqual(_availability(401, {"readOnly": True}), "")
        self.assertFalse(self.host.sent)

    async def test_media_errors_and_thumbnails(self):
        import base64
        import io
        import sqlite3

        from PIL import Image as PillowImage

        class Image:
            async def convert_to_file_path(self):
                raise ArithmeticError("external adapter")

        broken = Group("111", "", True)
        broken.get_messages = lambda: [Image(), *Group("111", "", True).get_messages()]
        images = await self.store.record_group_event(broken)
        self.assertEqual(len(images), 1)
        dest = self.store.media_dir / "rollback.png"
        with self.assertRaises(sqlite3.Error):
            self.store._persist_image(dest, b"simulated", ())
        self.assertFalse(dest.exists())
        dest.write_bytes(b"not an image")
        with self.assertRaises(OSError):
            self.plugin.web_api._thumbnail(dest)
        PillowImage.new("RGBA", (1000, 500), (10, 20, 30, 128)).save(dest)
        uri = self.plugin.web_api._thumbnail(dest)
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        with PillowImage.open(io.BytesIO(base64.b64decode(uri.split(",")[1]))) as image:
            self.assertEqual(image.size, (420, 210))
            self.assertEqual(image.getpixel((0, 0))[-1], 128)

    async def test_retry_only_failed_and_manual_cooldown(self):
        app = Quart("isolated")
        a, b = self.a.unified_msg_origin, self.b.unified_msg_origin
        self.host.reject = {b}
        result = await self.plugin.save_post(
            {"title": "补发验证 " + uuid4().hex, "content": "离线"}, event=self.b
        )
        self.host.reject.clear()
        for _ in range(2):
            async with app.test_request_context(
                "/fixture",
                method="POST",
                json={"slug": result["slug"], "retry_failed": True},
            ):
                r = await app.make_response(await self.plugin.web_api.broadcast_post())
                self.assertEqual(r.status_code, 200)
        await self.plugin.tool_blog_broadcast_post(
            self.a, result["slug"], target_groups="111,222"
        )
        self.assertEqual(self.host.sent, [a, b, b])

    async def test_lifecycle(self):
        await self.client.health()
        session = self.client._session
        await self.client.stats()
        self.assertIs(self.client._session, session)
        for i in range(8):
            self.plugin._enqueue_vision(str(i // 2), "local:GroupMessage:111")
        self.plugin._enqueue_vision("more", "local:GroupMessage:111")
        self.assertEqual(
            self.plugin.vision_status(),
            {"waiting": 4, "active": 0, "capacity": 4, "dropped": 1},
        )
        self.config["enable_group_recap"] = False
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE group_messages SET created_ts=?", (time.time() - 10 * 86400,)
            )
        await self.plugin.initialize()
        await self.plugin.initialize()
        self.assertEqual(len(self.plugin._workers), 4)
        self.assertEqual(
            sum(t.get_name() == "alice-blog-replies" for t in self.plugin._workers), 1
        )
        await asyncio.wait_for(self.plugin._vision_queue.join(), timeout=3)
        for _ in range(50):
            if not self.store.get_summary_stats()["known_groups"]:
                break
            await asyncio.sleep(0.01)
        self.assertFalse(self.store.get_summary_stats()["known_groups"])
        tasks = list(self.plugin._workers)
        await self.plugin.terminate()
        self.assertFalse(self.plugin._queued)
        self.assertTrue(all(t.done() for t in tasks))
        self.assertTrue(session.closed)


if __name__ == "__main__":
    unittest.main()
