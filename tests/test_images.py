from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from xianyu_crawler.exceptions import ImageFetchError
from xianyu_crawler.images import DownloadedImage, fetch_product_image
from xianyu_crawler.models import DetailImage, ItemDetail
from xianyu_crawler.service import XianyuService

JPEG = b"\xff\xd8\xff\xe0" + b"fake-jpeg-body"
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"fake-webp-body"


def test_fetch_product_image_prefers_ali_resized_variant() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if request.url.path.endswith("_960x960q85.jpg"):
            assert "cookie" not in request.headers
            return httpx.Response(
                200,
                content=WEBP,
                headers={"content-type": "image/webp"},
            )
        return httpx.Response(500)

    async def run() -> None:
        result = await fetch_product_image(
            "http://img.alicdn.com/bao/uploaded/i3/example.jpg",
            user_agent="TestImageClient/1.0",
            transport=httpx.MockTransport(handler),
        )
        assert requested == ["https://img.alicdn.com/bao/uploaded/i3/example.jpg_960x960q85.jpg"]
        assert result.url == "http://img.alicdn.com/bao/uploaded/i3/example.jpg"
        assert result.fetch_url == requested[0]
        assert result.data == WEBP
        assert result.mime_type == "image/webp"
        assert result.resized is True

    import asyncio

    asyncio.run(run())


def test_fetch_product_image_falls_back_to_original_url() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if "_960x960q85.jpg" in request.url.path or request.url.scheme == "https":
            return httpx.Response(404)
        return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpg"})

    async def run() -> None:
        result = await fetch_product_image(
            "http://img.alicdn.com/bao/uploaded/i3/example.jpg",
            transport=httpx.MockTransport(handler),
        )
        assert requested == [
            "https://img.alicdn.com/bao/uploaded/i3/example.jpg_960x960q85.jpg",
            "https://img.alicdn.com/bao/uploaded/i3/example.jpg",
            "http://img.alicdn.com/bao/uploaded/i3/example.jpg",
        ]
        assert result.fetch_url == requested[-1]
        assert result.mime_type == "image/jpeg"
        assert result.data == JPEG
        assert result.resized is False

    import asyncio

    asyncio.run(run())


def test_fetch_product_image_rejects_oversized_and_unsupported_content(monkeypatch) -> None:
    import asyncio

    import xianyu_crawler.images as images

    def html_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"<html>not an image</html>",
            headers={"content-type": "text/html"},
        )

    async def run_reject() -> None:
        with pytest.raises(ImageFetchError, match="无法下载商品图片"):
            await fetch_product_image(
                "https://example.com/not-image",
                transport=httpx.MockTransport(html_handler),
            )

        with pytest.raises(ImageFetchError, match="无效"):
            await fetch_product_image("file:///tmp/image.jpg")

        monkeypatch.setattr(images, "MAX_IMAGE_BYTES", 8)
        with pytest.raises(ImageFetchError, match="无法下载商品图片"):
            await fetch_product_image(
                "https://example.com/large.jpg",
                transport=httpx.MockTransport(lambda request: httpx.Response(200, content=JPEG)),
            )

    asyncio.run(run_reject())


class FakeDetailClient:
    def __init__(self, detail: ItemDetail) -> None:
        self.detail = detail
        self.calls: list[str] = []
        self.closed = False

    async def get_item_detail(self, item_id: str) -> ItemDetail:
        self.calls.append(item_id)
        return self.detail

    async def aclose(self) -> None:
        self.closed = True


def _detail(*image_urls: str) -> ItemDetail:
    return ItemDetail(
        id="1234567890123",
        title="测试商品",
        url="https://www.goofish.com/item?id=1234567890123",
        images=[DetailImage(url=url) for url in image_urls],
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


async def test_service_item_image_loads_only_requested_image_and_reuses_detail(store) -> None:
    detail = _detail(
        "http://img.alicdn.com/image-0.jpg",
        "http://img.alicdn.com/image-1.jpg",
    )
    fake = FakeDetailClient(detail)
    loaded: list[str] = []

    async def loader(url: str) -> DownloadedImage:
        loaded.append(url)
        return DownloadedImage(
            url=url,
            fetch_url=f"{url}_960x960q85.jpg",
            data=JPEG,
            mime_type="image/jpeg",
            resized=True,
        )

    service = XianyuService(store, fake, image_loader=loader)  # type: ignore[arg-type]
    try:
        payload = await service.get_item_image("1234567890123", 1)
        second = await service.get_item_image("1234567890123", 0)
    finally:
        await service.aclose()

    assert fake.calls == ["1234567890123"]
    assert loaded == [
        "http://img.alicdn.com/image-1.jpg",
        "http://img.alicdn.com/image-0.jpg",
    ]
    assert payload.item_id == "1234567890123"
    assert payload.title == "测试商品"
    assert payload.index == 1
    assert payload.image_count == 2
    assert payload.image_url == "http://img.alicdn.com/image-1.jpg"
    assert payload.fetch_url == "http://img.alicdn.com/image-1.jpg_960x960q85.jpg"
    assert payload.mime_type == "image/jpeg"
    assert payload.data == JPEG
    assert payload.resized is True
    assert second.index == 0
    assert fake.closed is True


async def test_service_item_image_reports_missing_images_and_bad_index(store) -> None:
    fake = FakeDetailClient(_detail())
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    try:
        with pytest.raises(ImageFetchError, match="没有可查看的图片"):
            await service.get_item_image("1234567890123")
        service.cache_detail(_detail("https://img.alicdn.com/one.jpg"))
        with pytest.raises(ValueError, match="图片索引超出范围"):
            await service.get_item_image("1234567890123", 2)
        with pytest.raises(ValueError, match="index 必须为整数"):
            await service.get_item_image("1234567890123", True)  # type: ignore[arg-type]
    finally:
        await service.aclose()
