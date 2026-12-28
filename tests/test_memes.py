"""Offline regression suite. No live group, blog, image or network access."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time
import unittest
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fixture import PLUGIN, ROOT, Group, create_plugin

# isort: split
from astrbot_plugin_alice_blog import meme_service
from astrbot_plugin_alice_blog.meme_match import Intent, content_key, moods, usable_url
from astrbot_plugin_alice_blog.meme_service import WINDOW, MemeService
from quart import Quart


def candidate(name, category="happy", desc="小熊开心地微笑", **extra):
    return {
        "hash": hashlib.sha256(str(name).encode()).hexdigest(),
        "category": category,
        "emotion": category,
        "desc": desc,
        "character": "小熊",
        "work": "森林茶会",
        "scope_mode": "public",
        **extra,
    }


class Magpie:
    """Replace all temporary slots on every search, as the real integration does."""

    def __init__(self):
        self.rows = []
        self.by_query = {}
        self.queries = []
        self.assets = []
        self.exports = []
        self.mutate = lambda item: item
        self.fail = set()

    async def search_meme_candidates(self, event, query, *, limit, filters):
        self.queries.append((event, query, limit, filters))
        values = self.by_query.get(query, self.rows)
        event.slots = {
            f"emoji_{i}": dict(value, emoji_id=f"emoji_{i}")
            for i, value in enumerate(values, 1)
        }
        await asyncio.sleep(0)
        return list(event.slots.values())

    async def export_meme_asset(self, emoji_id, event):
        self.exports.append(emoji_id)
        if emoji_id in self.fail:
            raise LookupError("expired slot")
        item = self.mutate(event.slots[emoji_id].copy())
        asset = SimpleNamespace(
            sha256=item.pop("actual_hash", item["hash"]), metadata=item, released=0
        )
        asset.release = lambda: setattr(asset, "released", asset.released + 1)
        self.assets.append(asset)
        return asset


class LocalMagpie(Magpie):
    def get_capabilities(self):
        return {"features": ["structured_search", "local_search"]}

    async def search_meme_candidates(self, event, query, *, limit, filters, local_only):
        assert local_only is True and filters["scope"] == "public"
        return await super().search_meme_candidates(
            event, query, limit=limit, filters=filters
        )


class Ferry:
    def __init__(self):
        self.calls = []
        self.seen = set()
        self.forced = None

    async def upload_asset(self, event, asset, **opts):
        self.calls.append((event, asset.sha256, opts))
        if isinstance(self.forced, BaseException):
            raise self.forced
        if self.forced is not None:
            return self.forced
        reused = asset.sha256 in self.seen
        self.seen.add(asset.sha256)
        return {
            "success": True,
            "url": f"https://img.example.org/{asset.sha256}.png",
            "reused": reused,
        }


class Match(unittest.TestCase):
    def test_reviewed_pool_and_reaction_constraints(self):
        schema = json.loads((PLUGIN / "_conf_schema.json").read_text("utf8"))
        pool = json.loads(schema["builtin_meme_pool"]["default"])
        self.assertEqual(len(pool), 14)
        self.assertEqual(len({usable_url(row["url"]) for row in pool}), 14)
        self.assertTrue(all(row["desc"] and row["caption"] for row in pool))
        self.assertFalse(any(Intent("喝茶看戏").score(row, near=True) for row in pool))
        drink = candidate(1, "happy", "小熊端起杯子喝水，神情惬意")
        self.assertGreater(Intent("喝茶看戏").score(drink, near=True), 0)
        self.assertEqual(Intent("喝茶看戏").score(drink), 0)
        for intent in (
            Intent("喝茶"),
            Intent("喝红茶看戏"),
            Intent("拿茶壶喝茶看戏"),
            Intent("喝茶看戏", character="白兔"),
            Intent("不要端杯，喝茶看戏"),
            Intent("紫水晶望远镜 喝茶看戏"),
            Intent("端茶看戏", "伤心"),
        ):
            self.assertEqual(intent.score(drink, near=True), 0, intent)
        reaction = Intent("嫌弃 震惊 拒绝", "无语")
        self.assertFalse(reaction.score(candidate(2, "surprised", "开心地惊呼")))
        self.assertFalse(reaction.score(candidate(3, "dumb", "发呆，面无表情")))
        self.assertGreater(reaction.score(candidate(4, "dumb", "翻白眼，神情无语")), 0)
        self.assertFalse(Intent("战术后仰震惊捂脸").score(drink, near=True))

    def test_details_outweigh_a_generic_mood(self):
        plain = candidate(1, desc="小熊戴着帽子微笑")
        correct = candidate(2, desc="小熊开心地骑自行车")
        for intent in (Intent("小熊骑自行车 开心"), Intent("骑自行车", emotion="开心")):
            self.assertEqual(intent.score(plain), 0)
            self.assertGreater(intent.score(correct), 0)
        self.assertGreater(
            Intent("好耶").score(correct),
            Intent("好耶").score(candidate(3, desc="窗前有一张桌子")),
        )
        self.assertFalse(Intent("晚安").score(candidate(4, "tired", "玩偶在空中漂浮")))
        self.assertGreater(
            Intent("晚安").score(candidate(5, "tired", "小熊在打瞌睡")), 0
        )

    def test_specific_actions_and_character(self):
        image = candidate(
            1, desc="小熊笑着举起茶杯", scenes=["拍桌", "鼓掌"], overlay_text="喝茶"
        )
        self.assertGreater(Intent("喝茶举杯", "开心", "小熊").score(image), 0)
        for query, emotion, character in [
            ("喝茶", "开心", "白兔"),
            ("拍桌", "开心", ""),
            ("鼓掌", "", ""),
            ("喝茶", "伤心", ""),
        ]:
            self.assertEqual(Intent(query, emotion, character).score(image), 0)
        self.assertEqual(
            Intent("喝茶").score(
                candidate(2, scenes=["喝茶"], tags=["茶杯"], overlay_text="喝茶")
            ),
            0,
        )
        self.assertEqual(
            Intent("开心").score(
                candidate(3, "angry", "气鼓鼓地拍桌", scenes=["开心"])
            ),
            0,
        )

    def test_synonyms_negation_and_short_queries(self):
        for q, cat in [
            ("笑", "happy"),
            ("困", "tired"),
            ("哭", "cry"),
            ("不开心", "sad"),
            ("好困", "tired"),
            ("困惑", "confused"),
            ("呜呜", "cry"),
            ("期待", "excitement"),
            ("不喜欢", "disgust"),
        ]:
            self.assertIn(cat, moods(q), q)
        self.assertNotIn("tired", moods("困惑"))
        self.assertNotIn("happy", moods("并非开心"))
        self.assertFalse(Intent("不要哭").score(candidate(1, "cry", "小熊在哭泣")))
        self.assertFalse(Intent("不开心").score(candidate(2)))
        self.assertFalse(Intent("不要喝茶，微笑").score(candidate(3, desc="喝茶微笑")))
        self.assertGreater(Intent("期待").score(candidate(4)), 0)
        self.assertGreater(
            Intent("画面里有红色围巾").score(candidate(5, desc="小熊戴着红色围巾")), 0
        )
        self.assertEqual(Intent("一张可转动的望远镜").score(candidate(6)), 0)

    def test_incompatible_caption_and_markup(self):
        item = candidate(1, desc="小熊[挥手] \\ <微笑>\n下行")
        for hint in ("生气", "开心地坐上飞船", "开心喝茶", "][x](https://example.org)"):
            self.assertEqual(
                Intent("开心", caption=hint).label(item),
                "小熊【挥手】 ／ ＜微笑＞ 下行",
            )
        self.assertEqual(Intent("开心", caption="好耶！").label(item), "好耶！")
        self.assertEqual(Intent("开心", caption="挥手").label(item), "挥手")
        for url in (
            "javascript:alert(1)",
            "http://",
            "https://name:password@example.org/",
            "https://example.org:bad/",
            "http://foo/a\nb",
        ):
            self.assertFalse(usable_url(url))
        self.assertFalse(content_key("emoji_1"))


class Memes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.plugin = create_plugin()
        self.addAsyncCleanup(self.plugin.terminate)
        self.path = ROOT / uuid4().hex
        self.config = self.plugin.config
        self.config.update(
            meme_mode="magpie_ferry",
            builtin_meme_pool=[],
            imgbed_folder="my/folder",
            imgbed_compress=False,
        )
        self.mag = Magpie()
        self.ferry = Ferry()
        self.event = Group("111")
        self.registry = {
            "astrbot_plugin_meme_magpie": SimpleNamespace(
                get_meme_integration_api=lambda: self.mag
            ),
            "astrbot_plugin_imgbed_ferry": self.ferry,
        }
        self.host = self.plugin.context
        self.host.get_registered_star = lambda name: SimpleNamespace(
            star_cls=self.registry.get(name)
        )
        self.reload()

    def reload(self):
        self.service = MemeService(self.host, self.config, self.path)
        self.plugin.meme_service = self.service

    async def asyncTearDown(self):
        self.assertFalse(self.host.sent)
        self.assertTrue(all(i.released == 1 for i in self.mag.assets))
        self.assertFalse(self.service._pending)

    async def test_six_reaction_prompts_use_distinct_local_images_and_real_captions(
        self,
    ):
        self.mag = LocalMagpie()
        self.assertTrue(self.service.get_status()["magpie_local_search"])
        self.mag.rows = [
            candidate(1, "excitement", "小熊双手握拳，神情兴奋开心"),
            candidate(2, "happy", "小熊端起杯子喝水，神情惬意"),
            candidate(3, "fear", "小熊双手捂脸，惊恐发抖"),
            candidate(4, "dumb", "小熊双手捧杯默默吸饮料"),
            candidate(5, "sigh", "小熊闭眼叹气"),
            candidate(6, "disgust", "小熊皱眉，嫌弃又无语"),
            candidate(7, "dumb", "小熊发呆"),
        ]
        cases = [
            ("两眼放光 兴奋吃瓜", "开心", "激动吃瓜", False),
            ("端茶杯浅笑喝茶看戏", "优雅", "爱丽丝优雅端茶微笑看戏", True),
            ("战术后仰震惊捂脸", "无语", "战术后仰目瞪口呆", True),
            ("端着茶杯 看热闹 悠闲微笑", "悠闲", "优雅看戏", True),
            ("趴在桌上叹气无语", "无语", "累趴叹气", True),
            ("嫌弃 震惊 拒绝", "无语", "震惊嫌弃", False),
        ]
        links = set()
        for query, emotion, caption, approximate in cases:
            with self.subTest(query=query):
                before = len(self.mag.queries)
                picked = await self.service.pick_meme(
                    Group("111"), query, emotion=emotion, caption=caption
                )
                self.assertTrue(picked["ok"], picked)
                self.assertLessEqual(len(self.mag.queries) - before, 3)
                self.assertEqual(picked["provider"], "magpie_ferry")
                self.assertEqual(picked["approximate"], approximate)
                self.assertNotIn(picked["url"], links)
                links.add(picked["url"])
                self.assertTrue(picked["markdown"].endswith("#meme)"))
                if approximate:
                    self.assertEqual(picked["caption"], picked["meta"]["scene"])
                    self.assertNotIn(caption, picked["markdown"])
        self.assertEqual(len(self.ferry.calls), 6)
        self.assertEqual(self.service.get_status()["recent_count"], 6)

    async def test_near_result_is_labelled_and_exact_results_have_priority(self):
        self.mag = LocalMagpie()
        drink = candidate(1, "happy", "小熊端起杯子喝水，神情惬意")
        self.mag.rows = [drink]
        preview = await self.service.search_magpie_preview("喝茶看戏")
        self.assertTrue(preview["items"][0]["approximate"])
        self.assertEqual(preview["items"][0]["scene"], drink["desc"])
        self.assertFalse(self.ferry.calls)
        self.assertFalse(self.service._history())
        self.mag.by_query["捧杯 端起杯子 喝水 吸饮料 惬意"] = [
            candidate(2, "relaxed", "小熊喝茶看戏")
        ]
        exact = await self.service.pick_meme(self.event, "喝茶看戏")
        self.assertFalse(exact["approximate"])
        self.assertIn("小熊喝茶", exact["caption"])
        self.mag.by_query.clear()
        result = await self.plugin.tool_blog_pick_meme(
            self.event, "喝茶看戏", caption="白兔喝红茶"
        )
        self.assertIn("近似匹配", result)
        self.assertIn(drink["desc"], result)
        self.assertIn("#meme)", result)
        self.assertNotIn("红茶", result)

    async def test_legacy_search_has_room_for_slow_vector_and_does_not_retry(self):
        self.assertFalse(self.service.get_status()["magpie_local_search"])
        self.mag.rows = [candidate(1, "happy", "小熊端起杯子喝水")]
        clock = SimpleNamespace(monotonic=lambda: 0, time=time.time)
        search = self.mag.search_meme_candidates

        async def slow(*args, **kwargs):
            rows = await search(*args, **kwargs)
            clock.monotonic = lambda: 37.46
            return rows

        self.mag.search_meme_candidates = slow
        with (
            patch.object(meme_service, "time", clock),
            patch.object(asyncio, "wait_for", wraps=asyncio.wait_for) as wait,
        ):
            rows = await self.service._candidates(
                self.mag, self.event, Intent("喝茶看戏"), {}
            )
        self.assertEqual(wait.await_args.kwargs["timeout"], 55)
        self.assertEqual(len(self.mag.queries), 1)
        self.assertEqual(rows[0][1]["hash"], self.mag.rows[0]["hash"])

    async def test_search_budget_and_provider_failures_use_only_matching_fallback(self):
        self.mag = LocalMagpie()
        self.mag.rows = [candidate(1)]
        self.config.update(
            meme_mode="auto",
            builtin_meme_pool=[
                {"name": "开心", "url": "https://img.example.org/a.png"}
            ],
        )
        stopped = asyncio.Event()

        async def stall(*a, **kw):
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        with (
            patch.object(meme_service, "LOCAL_SEARCH_SECONDS", 0.04),
            patch.object(self.mag, "search_meme_candidates", side_effect=stall),
        ):
            result = await self.service.pick_meme(self.event, "开心")
            self.assertTrue(stopped.is_set())
            self.assertEqual(result["provider"], "builtin_pool")
            failed = await self.service.pick_meme(self.event, "伤心")
            self.assertIn("检索超时", failed["error"])
            self.assertFalse(self.ferry.calls)
        self.config["builtin_meme_pool"][0]["url"] = "https://img.example.org/b.png"
        self.ferry.forced = TimeoutError()
        result = await self.service.pick_meme(self.event, "开心")
        self.assertEqual(result["provider"], "builtin_pool")
        self.assertEqual(len(self.ferry.calls), 1)
        self.assertFalse(self.service.list_cloud_cache())
        with patch.object(
            self.service, "_external", new=AsyncMock(side_effect=LookupError("private"))
        ):
            self.config["builtin_meme_pool"][0]["url"] = "https://img.example.org/c.png"
            result = await self.service.pick_meme(self.event, "开心")
            self.assertEqual(result["provider"], "builtin_pool")
            self.assertNotIn("private", str(result))

    async def test_different_events_can_upload_in_parallel_without_repeating(self):
        self.mag.rows = [candidate(1), candidate(2)]
        upload = self.ferry.upload_asset
        waiting, resume = asyncio.Event(), asyncio.Event()

        async def gated(event, asset, **kwargs):
            if event is self.event:
                waiting.set()
                await resume.wait()
            return await upload(event, asset, **kwargs)

        self.ferry.upload_asset = gated
        first = asyncio.create_task(self.service.pick_meme(self.event, "开心"))
        try:
            await asyncio.wait_for(waiting.wait(), timeout=3)
            second = await asyncio.wait_for(
                self.service.pick_meme(Group("222"), "开心"), timeout=3
            )
            self.assertFalse(first.done())
        finally:
            resume.set()
            result = await first
        self.assertNotEqual(second["url"], result["url"])
        self.assertEqual(len(self.ferry.calls), 2)
        self.assertEqual(self.service.get_status()["recent_count"], 2)

    async def test_recycled_slot_never_maps_to_an_old_url(self):
        with closing(sqlite3.connect(self.service.db_path)) as db, db:
            db.execute(
                "INSERT INTO meme_usage_cache(emoji_id,url,last_used_ts,last_used_at) VALUES ('emoji_1','https://old.example.org/1.png',1,'old')"
            )
        first = candidate("first")
        second = candidate("second", "cry", "小熊在哭泣")
        self.mag.rows = [first]
        a = await self.service.pick_meme(self.event, "开心", character="小熊")
        self.mag.rows = [second]
        b = await self.service.pick_meme(self.event, "哭", caption="微笑")
        self.assertIn(first["hash"], a["url"])
        self.assertIn(second["hash"], b["url"])
        self.assertEqual(b["caption"], second["desc"])
        self.assertEqual(self.mag.exports, ["emoji_1", "emoji_1"])
        self.assertEqual(
            self.mag.queries[0][2:], (24, {"scope": "public", "character": "小熊"})
        )
        self.assertEqual(
            self.ferry.calls[0],
            (
                self.event,
                first["hash"],
                {"folder": "my/folder", "compress": False, "output_format": "url"},
            ),
        )
        self.assertEqual(self.service.get_status()["legacy_cache_count"], 1)
        self.assertEqual(len(self.service.list_cloud_cache()), 2)
        self.assertEqual(self.service.delete_cloud_cache(), 2)
        self.assertEqual(self.service.get_status()["legacy_cache_count"], 1)
        self.assertEqual(self.service.get_status()["recent_count"], 2)

    async def test_different_id_same_hash_and_reload(self):
        a, b = candidate(1), candidate(2)
        self.mag.rows = [a]
        first = await self.service.pick_meme(self.event, "开心")
        self.reload()
        self.mag.rows = [b, a, a]
        second = await self.service.pick_meme(Group("222"), "开心")
        self.assertNotEqual(first["url"], second["url"])
        third = await self.service.pick_meme(Group("333"), "开心")
        self.assertEqual(first["url"], third["url"])
        self.assertIn("reused", third["provider"])
        self.assertEqual(len(self.ferry.calls), 3)
        self.assertEqual(self.service.list_cloud_cache()[0]["use_count"], 2)

    async def test_concurrent_cover_body_never_repeat_in_turn(self):
        self.mag.rows = [candidate(i) for i in range(3)]
        picks = await asyncio.gather(
            *(self.service.pick_meme(self.event, "开心") for _ in range(4))
        )
        self.assertEqual(len({r["url"] for r in picks if r["ok"]}), 3)
        self.assertFalse(picks[-1]["ok"])
        self.assertEqual(len(self.ferry.calls), 3)

    async def test_reject_ambiguous_private_or_replaced_assets(self):
        self.mag.rows = [
            candidate(1, scope_mode="local"),
            candidate(2, scope_mode=""),
            candidate(3, hash=""),
            candidate(4, hash="emoji_1"),
        ]
        self.assertFalse((await self.service.pick_meme(self.event, "开心"))["ok"])
        self.assertFalse(self.mag.exports)
        self.mag.rows = [candidate(1)]
        for bad in (
            {"actual_hash": "a" * 64},
            {"scope_mode": "local"},
            {"scope_mode": None},
            {"hash": "b" * 64, "actual_hash": self.mag.rows[0]["hash"]},
            {"desc": "满眼泪水", "category": "cry", "emotion": "cry"},
        ):
            self.mag.mutate = lambda item, bad=bad: {**item, **bad}
            self.assertFalse(
                (await self.service.pick_meme(self.event, "开心"))["ok"], bad
            )
        self.assertFalse(self.ferry.calls)
        self.assertFalse(self.service._history())

    async def test_expired_export_tries_next_valid_candidate(self):
        self.mag.rows = [candidate(1), candidate(2)]
        self.mag.fail.add("emoji_1")
        with patch(
            "astrbot_plugin_alice_blog.meme_service.random.random", return_value=0
        ):
            picked = await self.service.pick_meme(self.event, "开心")
        self.assertEqual(self.mag.exports, ["emoji_1", "emoji_2"])
        self.assertIn(self.mag.rows[1]["hash"], picked["url"])

    async def test_retry_only_uses_new_search_slots(self):
        old, new = candidate(1), candidate(2)
        self.mag.by_query = {"开心": [old], "happy": [new]}
        await self.service.pick_meme(self.event, "开心")
        self.mag.rows = [candidate(3, "cry", "小熊在流泪")]
        await self.service.pick_meme(self.event, "哭")
        result = await self.service.pick_meme(Group("111"), "开心")
        self.assertIn(new["hash"], result["url"])
        self.assertEqual([q[1] for q in self.mag.queries[-2:]], ["开心", "happy"])

    async def test_refresh_the_previous_query_if_wider_search_misses(self):
        old = candidate(1)
        self.mag.by_query = {"开心": [old], "happy": []}
        await self.service.pick_meme(self.event, "开心")
        self.mag.rows = [candidate(3, "cry", "小熊在流泪")]
        await self.service.pick_meme(self.event, "哭")
        result = await self.service.pick_meme(Group("111"), "开心")
        self.assertIn(old["hash"], result["url"])
        self.assertEqual(
            [q[1] for q in self.mag.queries[-3:]], ["开心", "happy", "开心"]
        )

    async def test_ferry_errors_release_handles_never_poison_history(self):
        self.mag.rows = [candidate("test")]
        for response in (
            {"success": False},
            {"success": True, "url": "bad"},
            TimeoutError(),
            RuntimeError("untrusted"),
        ):
            self.ferry.forced = response
            result = await self.service.pick_meme(self.event, "开心")
            self.assertFalse(result["ok"])
            self.assertNotIn("untrusted", result["error"])
        self.assertFalse(self.service._history())
        self.assertFalse(self.service.list_cloud_cache())
        self.ferry.forced = None
        self.assertTrue((await self.service.pick_meme(self.event, "开心"))["ok"])

    async def test_cancellation_releases_handle_and_lock(self):
        self.mag.rows = [candidate(1)]
        self.ferry.forced = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.service.pick_meme(self.event, "开心")
        self.assertFalse(self.service._history())
        self.ferry.forced = None
        self.assertTrue((await self.service.pick_meme(self.event, "开心"))["ok"])

    async def test_shared_link_and_builtin_meme_markdown(self):
        self.mag.rows = [candidate(1)]
        a = await self.service.pick_meme(self.event, "开心")
        self.config.update(
            meme_mode="builtin_pool",
            builtin_meme_pool=[{"url": a["url"] + "#old", "name": "开心"}],
        )
        self.assertFalse((await self.service.pick_meme(self.event, "开心"))["ok"])
        self.config["builtin_meme_pool"].append(
            {"name": "开心[挥手]", "url": "https://img.example.org/a(1).png?v=2#tab"}
        )
        b = await self.service.pick_meme(self.event, "开心")
        self.assertEqual(
            b["markdown"],
            "![表情:开心【挥手】](https://img.example.org/a%281%29.png?v=2#meme)",
        )
        self.assertFalse(self.plugin._extract_first_content_image(b["markdown"]))

    async def test_matching_fallback_only_and_disabled_mode(self):
        self.registry.clear()
        self.config.update(
            meme_mode="auto",
            builtin_meme_pool=[
                {
                    "name": "喝茶看戏",
                    "emotion": "悠闲,喝茶,吃瓜",
                    "url": "https://img.example.org/tea.png",
                }
            ],
        )
        self.assertFalse((await self.service.pick_meme(self.event, "大哭"))["ok"])
        self.assertFalse(
            (await self.service.pick_meme(self.event, "喝茶", character="白兔"))["ok"]
        )
        self.assertTrue(
            (await self.service.pick_meme(self.event, "喝茶", emotion="悠闲"))["ok"]
        )
        self.config["meme_mode"] = "disabled"
        self.assertIn(
            "关闭", (await self.service.pick_meme(self.event, "喝茶"))["error"]
        )
        self.assertFalse(self.ferry.calls)

    async def test_preview_is_public_read_only_and_omits_ids(self):
        self.mag.rows = [
            candidate(1, overlay_text="好耶", origin_target="hidden"),
            candidate(2, scope_mode="local"),
        ]
        self.config["builtin_meme_pool"] = [
            {"name": "开心", "url": "https://img.example.org/thumb.png"}
        ]
        app = Quart(__name__)
        for src in ("magpie", "builtin"):
            async with app.test_request_context(
                "/memes/test", method="POST", json={"source": src, "emotion": "开心"}
            ):
                data = (await (await self.plugin.web_api.test_meme()).get_json())[
                    "data"
                ]
            self.assertTrue(data["ok"])
            if src == "magpie":
                self.assertEqual(len(data["items"]), 1)
                self.assertEqual(data["items"][0]["overlay"], "好耶")
                for field in (
                    "emoji_1",
                    "hidden",
                    "hash",
                    "origin_target",
                    "url",
                    "path",
                ):
                    self.assertNotIn(field, json.dumps(data))
        preview_event = self.mag.queries[0][0]
        self.assertFalse(preview_event.is_admin())
        self.assertFalse(preview_event.get_group_id())
        self.assertFalse(self.mag.exports)
        self.assertFalse(self.ferry.calls)
        self.assertFalse(self.service._history())
        await self.service.pick_meme(self.event, "开心")
        after = await self.service.search_magpie_preview("开心")
        self.assertTrue(after["items"][0]["recent"])

    async def test_persistent_rotation_window_and_expiry(self):
        self.config.update(
            meme_mode="builtin_pool",
            builtin_meme_pool=[
                {"name": "开心", "url": f"https://img.example.org/{i}.png"}
                for i in range(WINDOW + 1)
            ],
        )
        results = [
            await self.service.pick_meme(Group(), "开心") for _ in range(WINDOW + 2)
        ]
        self.assertEqual(len({p["url"] for p in results[:-1]}), WINDOW + 1)
        self.assertEqual(results[0]["url"], results[-1]["url"])
        self.assertEqual(self.service.get_status()["recent_count"], WINDOW)
        with patch(
            "astrbot_plugin_alice_blog.meme_service.time.time",
            return_value=time.time() + 8 * 86400,
        ):
            self.assertFalse(self.service._history())

    async def test_llm_receives_current_verified_image_and_scene(self):
        self.mag.rows = [candidate(1, desc="小熊开心地挥手", overlay_text="早呀")]
        text = await self.plugin.tool_blog_pick_meme(
            self.event, "挥手", caption="开心地吃冰淇淋", emotion="开心"
        )
        self.assertIn("小熊开心地挥手", text)
        self.assertIn("早呀", text)
        self.assertIn("#meme)", text)
        self.assertNotIn("冰淇淋", text)
        self.assertNotIn("emoji_", text)
        self.assertIn(
            "未配图", await self.plugin.tool_blog_pick_meme(self.event, "挥手")
        )


if __name__ == "__main__":
    unittest.main()
