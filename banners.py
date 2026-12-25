"""Carousel management shared by the AstrBot dashboard and the LLM tool."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import io
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from PIL import Image, ImageOps

from .blog_client import AliceBlogClient, BlogAPIError
from .group_archive import GroupImageAssetHandle

DEVICES = {"desktop": "桌面", "mobile": "手机"}
ACTIONS = {
    "add": "添加",
    "replace": "替换",
    "delete": "删除",
    "move": "移动",
    "reset": "恢复原图",
}
UPLOAD_LIMIT = 8 * 1024 * 1024


def describe_gallery(device: str, state: dict[str, Any]) -> str:
    """Report the positions, without sending URL query parameters to a chat."""
    items = state["items"]
    lines = [
        f"{DEVICES[device]}轮播（{device}）共 {len(items)} 张，version={state['version']}"
    ]
    for index, item in enumerate(items, 1):
        path = item.split("?", 1)[0].split("#", 1)[0]
        if len(path) > 160:
            path = path[:82] + "…" + path[-76:]
        lines.append(f"{index}. {path}")
    if not items:
        lines.append("当前只显示主题背景。")
    return "\n".join(lines)


async def manage_banners(
    client: AliceBlogClient,
    action: str,
    device: str,
    version: str,
    index: int,
    url: str,
    to: int,
) -> str:
    if action == "list":
        if device not in (*DEVICES, "", "all"):
            return "请指定 desktop（桌面）、mobile（手机）或 all（两端）。"
        data = await client.get_banners()
        names = [device] if device in DEVICES else list(DEVICES)
        return "\n\n".join(describe_gallery(name, data[name]) for name in names)
    if device not in DEVICES or action not in ACTIONS:
        return "请明确指定一端 desktop 或 mobile，以及 add、replace、delete、move 或 reset 操作。"
    if not version.strip():
        return "请先使用 list 查看该端轮播，把返回的 version 原样传入，避免改错图片。"
    edit: dict[str, Any] = {"version": version.strip(), "action": action}
    if action in ("replace", "delete", "move") or (action == "add" and index != 0):
        if type(index) is not int or index < 1:
            return "请先查看轮播列表，图片编号从 1 开始。"
        edit["index"] = index
    if action == "move":
        if type(to) is not int or to < 1:
            return "请提供从 1 开始的目标位置 to。"
        edit["to"] = to
    if action in ("add", "replace"):
        if not url.strip():
            return "请指定公开的图片直链或 /assets/ 站内路径。"
        edit["url"] = url.strip()
    result = await client.edit_banners(device, edit)
    message = (
        "顺序和图片没有变化。"
        if result.get("unchanged")
        else f"已完成{ACTIONS[action]}。"
    )
    return f"{message}\n{describe_gallery(device, result)}"


class DashboardUpload:
    """Use a distinct, non-admin identity under the uploader's normal quota."""

    unified_msg_origin = "astrbot_plugin_alice_blog:WebUI:carousel"

    def get_sender_id(self) -> str:
        return "astrbot_plugin_alice_blog:webui"

    def get_group_id(self) -> str:
        return ""

    def is_admin(self) -> bool:
        return False


def _prepare_upload(encoded: str, destination: Path) -> GroupImageAssetHandle:
    if (
        not isinstance(encoded, str)
        or not encoded
        or len(encoded) > (UPLOAD_LIMIT + 2) // 3 * 4
    ):
        raise BlogAPIError("请上传不超过 8 MB 的静态图片。", 400)
    try:
        data = base64.b64decode(encoded, validate=True)
        if not data or len(data) > UPLOAD_LIMIT:
            raise BlogAPIError("请上传不超过 8 MB 的静态图片。", 400)
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
            if source.width * source.height > 24_000_000 or getattr(
                source, "is_animated", False
            ):
                raise BlogAPIError("请使用 2400 万像素以内的静态图片。", 400)
            # Normalize after rotation and never forward GPS or other metadata.
            source.thumbnail((2560, 2560), Image.Resampling.LANCZOS)
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.info.clear()
            image.save(destination, format="WEBP", quality=90, method=4)
    except (binascii.Error, ValueError, OSError, Image.DecompressionBombError) as exc:
        raise BlogAPIError("请使用有效的 JPG、PNG 或 WebP 静态图片。", 400) from exc
    now = time.time()
    blob = destination.read_bytes()
    return GroupImageAssetHandle(
        source="astrbot_plugin_alice_blog",
        asset_id=destination.stem,
        name=destination.name,
        mime="image/webp",
        size=len(blob),
        sha256=hashlib.sha256(blob).hexdigest(),
        issued_at=now,
        expires_at=now + 300,
        _file_path=destination,
    )


async def upload_banner(ferry: Any, encoded: str) -> str:
    if not callable(getattr(ferry, "upload_asset", None)):
        raise BlogAPIError("图床插件不可用，可直接粘贴图片地址。", 503)
    with tempfile.TemporaryDirectory(prefix="alice-carousel-") as work:
        handle = await asyncio.to_thread(
            _prepare_upload, encoded, Path(work) / f"banner_{uuid4().hex}.webp"
        )
        try:
            res = await ferry.upload_asset(
                DashboardUpload(),
                handle,
                folder="alice-blog/banners",
                compress=False,
                output_format="url",
            )
        except Exception as exc:
            raise BlogAPIError(
                "图床上传失败，请检查图床插件或改用图片地址。", 502
            ) from exc
    if not isinstance(res, dict) or not res.get("success"):
        raise BlogAPIError("图床未确认上传，请检查图床权限和配额。", 502)
    url = str(res.get("url") or "").strip()
    link = urlsplit(url)
    if (
        link.scheme not in ("https", "http")
        or not link.hostname
        or link.username
        or link.password
    ):
        raise BlogAPIError("图床没有返回可用的图片网址。", 502)
    return url
