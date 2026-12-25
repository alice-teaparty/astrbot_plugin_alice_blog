"""Read image payloads with a hard byte limit, including chunked HTTP responses."""

from __future__ import annotations

from pathlib import Path

import aiohttp


def read_limited(path: Path, limit: int) -> bytes:
    if not path.is_file() or path.stat().st_size > limit:
        return b""
    with path.open("rb") as file:
        data = file.read(limit + 1)
    return data if len(data) <= limit else b""


async def download_image(url: str, limit: int) -> bytes:
    async with (
        aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=18, connect=6),
            headers={
                "Accept": "image/*",
                "User-Agent": "Mozilla/5.0 AliceTeaParty/2.0",
            },
        ) as session,
        session.get(url, max_redirects=4) as response,
    ):
        response.raise_for_status()
        if (response.content_length or 0) > limit:
            return b""
        buf = bytearray()
        async for block in response.content.iter_chunked(65536):
            if len(buf) + len(block) > limit:
                return b""
            buf.extend(block)
        return bytes(buf)
