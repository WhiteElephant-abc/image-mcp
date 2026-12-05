#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=2.0.0,<3", "httpx>=0.27.0"]
# ///
"""Image Fetch MCP server：拉取 http/https 图片 URL，并以图像内容返回给模型。"""

import argparse
import asyncio
import base64
import os
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ImageContent, TextContent
from pydantic import Field

mcp = MCPServer("Image Fetch")

# Anthropic API 单张图片上限为 5 MB（原始字节）。
MAX_IMAGE_BYTES = 5 * 1024 * 1024
SUPPORTED_FORMATS = ("image/png", "image/jpeg", "image/gif", "image/webp")
REQUEST_TIMEOUT = httpx.Timeout(60.0, connect=15.0)
MAX_ATTEMPTS = 3

_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    """进程级共享的 HTTP 客户端。"""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            follow_redirects=True,
            trust_env=False,
            # 显式读取标准代理变量；不依赖 httpx 解析 NO_PROXY（IPv6 条目会报错）。
            proxy=os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY") or None,
            timeout=REQUEST_TIMEOUT,
            headers={"User-Agent": "image-fetch-mcp/1.0"},
        )
    return _client


def _sniff_format(data: bytes) -> str | None:
    """按文件魔数识别图片格式，只返回模型支持的格式。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _text(message: str) -> TextContent:
    return TextContent(type="text", text=message)


def _too_large(size: int) -> TextContent:
    return _text(
        f"获取图片失败: 图片 {size / (1024 * 1024):.1f} MB，"
        f"超过单张 {MAX_IMAGE_BYTES // (1024 * 1024)} MB 上限"
    )


async def _download(url: str) -> list[TextContent | ImageContent]:
    if not url.lower().startswith(("http://", "https://")):
        return [_text("获取图片失败: URL 必须以 http:// 或 https:// 开头")]

    client = _http()
    last_error = ""

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            async with client.stream("GET", url) as response:
                if response.status_code in (500, 502, 503, 504) and attempt < MAX_ATTEMPTS:
                    await asyncio.sleep(0.5 * 2 ** (attempt - 1))
                    continue

                if response.status_code != 200:
                    return [
                        _text(f"获取图片失败: 服务器返回 HTTP {response.status_code}")
                    ]

                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
                    return [_too_large(int(declared))]

                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_IMAGE_BYTES:
                        return [_too_large(len(body))]

                content_type = (
                    response.headers.get("content-type", "")
                    .split(";")[0]
                    .strip()
                    .lower()
                )
                break
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < MAX_ATTEMPTS:
                await asyncio.sleep(0.5 * 2 ** (attempt - 1))
                continue
            return [_text(f"获取图片失败: {last_error}")]
        except httpx.HTTPError as exc:
            return [_text(f"获取图片失败: {type(exc).__name__}: {exc}")]
    else:
        return [_text(f"获取图片失败: {last_error}")]

    data = bytes(body)
    image_format = _sniff_format(data)
    if image_format is None:
        if content_type.startswith("image/"):
            return [
                _text(
                    f"获取图片失败: 不支持的图片格式 {content_type}"
                    "（支持 PNG、JPEG、GIF、WebP）"
                )
            ]
        return [
            _text(
                "获取图片失败: URL 返回的内容不是支持的图片"
                f"（Content-Type: {content_type or '未知'}）"
            )
        ]

    return [
        _text(f"已获取图片: {image_format}, {len(data) / 1024:.1f} KB"),
        ImageContent(
            type="image",
            data=base64.b64encode(data).decode("ascii"),
            mimeType=image_format,
        ),
    ]


@mcp.tool(structured_output=False)
async def fetch_image(
    url: Annotated[
        str, Field(description="图片的 http/https URL，例如 Figma 返回的图片链接")
    ],
) -> list[TextContent | ImageContent]:
    """下载 URL 指向的图片并以图像内容返回。"""
    return await _download(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="Image Fetch MCP server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8137)
    args = parser.parse_args()
    mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
