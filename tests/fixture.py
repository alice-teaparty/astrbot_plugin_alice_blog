"""Isolated AstrBot host. Everything is local, including the fake transport."""

from __future__ import annotations

import json
import mimetypes
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

PLUGIN = Path(__file__).resolve().parents[1]
ROOT = Path(tempfile.mkdtemp(prefix="tea-fixture-")).resolve()
os.environ["ASTRBOT_ROOT"] = str(ROOT)
os.chdir(ROOT)
sys.path.insert(0, str(PLUGIN.parent))

from astrbot_plugin_alice_blog.main import AliceBlogPlugin
from quart import Quart


class TestFerry:
    """Return a fixture asset, never send image bytes to an external service."""

    def __init__(self):
        self.saved = []
        self.ok = True

    async def upload_asset(self, event, asset, **options):
        self.saved.append((event, asset, await asset.read_bytes(), options))
        return {
            "success": self.ok,
            "url": "http://127.0.0.1:41783/assets/banner-d2.webp?fixture",
        }


class FakePersona:
    personas_v3 = (
        {"name": "妹妹爱丽丝", "prompt": "你是爱丽丝，语气有点俏皮。"},
        {"name": "茶会主人", "prompt": "你是安静的茶会主人。"},
    )

    async def get_default_persona_v3(self):
        return self.personas_v3[0]

    def get_persona_v3_by_id(self, name):
        return next((p for p in self.personas_v3 if p["name"] == name), None)


class TestHost:
    def __init__(self):
        self.routes = []
        self.sent = []
        self.reject = set()
        self.calls = 0
        self.persona_manager = FakePersona()
        self.prompts = []
        self.ferry = None

    def register_web_api(self, path, fn, methods, desc):
        self.routes.append((path, fn, methods))

    def get_registered_star(self, name):
        if name == "astrbot_plugin_imgbed_ferry" and self.ferry:
            return SimpleNamespace(star_cls=self.ferry)
        return None

    def meta(self):
        return SimpleNamespace(id="茶会 · 本地测试")

    def get_all_providers(self):
        return [self]

    def get_provider_by_id(self, name):
        return self if name == self.meta().id else None

    async def llm_generate(self, **kwargs):
        self.prompts.append(kwargs)
        return SimpleNamespace(
            role="assistant", completion_text="那就给你留一杯热可可，奶泡也一起留着。"
        )

    def get_using_provider(self, umo=None):
        return self

    async def text_chat(self, **kwargs):
        self.calls += 1
        return SimpleNamespace(completion_text="月下的一枚金色怀表")

    async def send_message(self, umo, chain):
        self.sent.append(umo)
        return umo not in self.reject


class Image:
    async def convert_to_file_path(self):
        return str(PLUGIN / "logo.png")


class Group:
    def __init__(self, gid="", text="", image=False, platform="local"):
        self.gid = gid
        self.text = text
        self.image = image
        self.unified_msg_origin = (
            f"{platform}:GroupMessage:{gid}" if gid else "local:FriendMessage:private"
        )

    def is_admin(self):
        return getattr(self, "admin", False)

    def get_group_id(self):
        return self.gid

    def get_sender_id(self):
        return "fixture"

    def get_sender_name(self):
        return "旅人"

    def get_message_str(self):
        return self.text

    def get_messages(self):
        return [Image()] if self.image else []


def create_plugin():
    config = {
        name: value.get("default")
        for name, value in json.loads(
            (PLUGIN / "_conf_schema.json").read_text(encoding="utf8")
        ).items()
    }
    config.update(
        blog_url="http://127.0.0.1:41783",
        api_key="local-fixture-only",
        vision_queue_size=4,
    )
    plugin = AliceBlogPlugin(TestHost(), config)
    assert plugin.group_archive.db_path.resolve().is_relative_to(ROOT)
    return plugin


def test_host():
    mimetypes.add_type("text/javascript", ".js")
    plugin = create_plugin()
    plugin.context.ferry = TestFerry()
    app = Quart(
        "local-tea-fixture",
        static_folder=str(PLUGIN / "pages/dashboard"),
        static_url_path="",
    )
    for path, fn, methods in plugin.context.routes:
        app.add_url_rule("/api" + path, view_func=fn, methods=methods)

    @app.get("/")
    async def dashboard():
        return await app.send_static_file("index.html")

    @app.post("/_fixture/check-letters")
    async def check_letters():
        # Only registered on this loopback test host. Drive one full cycle
        # without speeding up the production clock or touching real visitors.
        await plugin.replies.tick()
        return {"ok": True}

    @app.before_serving
    async def start():
        await plugin.initialize()
        await plugin.on_group_message_archive(Group("111", "这里有只怀表。"))
        await plugin.on_group_message_archive(
            Group("111", "[QQ component|QQ图片]", True)
        )

    app.after_serving(plugin.terminate)
    app.run(host="127.0.0.1", port=41784, debug=False, use_reloader=False)


if __name__ == "__main__":
    test_host()
