"""按需下载商品图片，供 MCP 图片工具使用。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

import httpx

from .config import REQUEST_TIMEOUT_SECONDS, VERIFY_SSL
from .exceptions import ImageFetchError

MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_ACCEPT = "image/jpeg,image/png,image/webp,image/gif,*/*;q=0.5"
DEFAULT_IMAGE_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36"
)
_RESIZED_SUFFIX = "_960x960q85.jpg"
_RESIZED_PATTERN = re.compile(r"_\d+x\d+(?:q\d+)?(?:\.[a-z0-9]+)?$", re.IGNORECASE)
_SUPPORTED_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
}


@dataclass(frozen=True)
class DownloadedImage:
    """下载成功的图片数据。"""

    url: str
    fetch_url: str
    data: bytes
    mime_type: str
    resized: bool


async def fetch_product_image(
    url: str,
    *,
    user_agent: str | None = None,
    verify_ssl: bool = VERIFY_SSL,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> DownloadedImage:
    """下载一张商品图片。

    对阿里 CDN 优先请求 960px 的小尺寸变体，降低 AI 视觉输入的图片体积；
    小图失败时回退到原图。只接受 JPEG / PNG / GIF / WebP。
    """

    original = str(url or "").strip()
    parsed = urlsplit(original)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ImageFetchError("图片地址无效，无法下载。")

    candidates: list[tuple[str, bool]] = []
    resized_url = _resized_variant(original)
    if resized_url:
        candidates.append((resized_url, True))
    for candidate in (_https_variant(original), original):
        if candidate and candidate not in {entry[0] for entry in candidates}:
            candidates.append((candidate, False))

    headers = {
        "User-Agent": user_agent or DEFAULT_IMAGE_USER_AGENT,
        "Accept": IMAGE_ACCEPT,
        "Referer": "https://www.goofish.com/",
    }
    errors: list[str] = []
    async with httpx.AsyncClient(
        headers=headers,
        follow_redirects=True,
        timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
        verify=verify_ssl,
        transport=transport,
    ) as client:
        for candidate, resized in candidates:
            try:
                async with client.stream("GET", candidate) as response:
                    if response.status_code != 200:
                        errors.append(f"HTTP {response.status_code}")
                        continue
                    content_length = response.headers.get("content-length")
                    if content_length:
                        try:
                            if int(content_length) > MAX_IMAGE_BYTES:
                                errors.append("图片超过大小限制")
                                continue
                        except ValueError:
                            pass
                    chunks: list[bytes] = []
                    total = 0
                    too_large = False
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > MAX_IMAGE_BYTES:
                            too_large = True
                            break
                        chunks.append(chunk)
                    if too_large:
                        errors.append("图片超过大小限制")
                        continue
                    data = b"".join(chunks)
                    if not data:
                        errors.append("图片内容为空")
                        continue
                    mime_type = _detect_image_mime(data) or _normalize_content_type(
                        response.headers.get("content-type")
                    )
                    if not mime_type or mime_type not in _SUPPORTED_MIME_TYPES:
                        errors.append("图片格式不受支持")
                        continue
                    return DownloadedImage(
                        url=original,
                        fetch_url=str(response.url),
                        data=data,
                        mime_type=mime_type,
                        resized=resized,
                    )
            except httpx.HTTPError as exc:
                errors.append(type(exc).__name__)
                continue

    detail = "、".join(dict.fromkeys(errors)) if errors else "没有可用地址"
    raise ImageFetchError(f"无法下载商品图片（{detail}）。请稍后重试，或直接在闲鱼页面查看。")


def _https_variant(url: str) -> str | None:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return urlunsplit(("https", parsed.netloc, parsed.path, parsed.query, parsed.fragment))


def _resized_variant(url: str) -> str | None:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.query or parsed.fragment:
        return None
    host = (parsed.hostname or "").lower()
    if not (
        host == "alicdn.com"
        or host.endswith(".alicdn.com")
        or host == "taobaocdn.com"
        or host.endswith(".taobaocdn.com")
    ):
        return None
    if not parsed.path or _RESIZED_PATTERN.search(parsed.path):
        return None
    return f"https://{parsed.netloc}{parsed.path}{_RESIZED_SUFFIX}"


def _normalize_content_type(value: str | None) -> str | None:
    if not value:
        return None
    mime_type = value.split(";", 1)[0].strip().lower()
    if mime_type == "image/jpg":
        return "image/jpeg"
    return mime_type


def _detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None
