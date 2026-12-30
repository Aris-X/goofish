from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from xianyu_crawler.exceptions import (
    InvalidItemIdError,
    NotLoggedInError,
    RiskControlError,
    RiskCooldownError,
)
from xianyu_crawler.models import Item, ItemDetail, SearchQuery, SearchResult
from xianyu_crawler.service import XianyuService, normalize_item_id


def _item(item_id: str) -> Item:
    return Item(
        id=item_id,
        title=f"商品 {item_id}",
        price=10.0,
        url=f"https://www.goofish.com/item?id={item_id}",
    )


class FakeClient:
    def __init__(self, pages: dict[int, tuple[list[Item], bool, int | None]]) -> None:
        self.pages = pages
        self.calls: list[int] = []
        self.closed = False

    async def search_page(self, query: SearchQuery) -> SearchResult:
        self.calls.append(query.page)
        items, has_more, total = self.pages.get(query.page, ([], False, 0))
        return SearchResult(
            keyword=query.keyword,
            page=query.page,
            page_size=query.page_size,
            total=total,
            has_more=has_more,
            items=items,
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    async def aclose(self) -> None:
        self.closed = True


def test_service_aggregates_pages_dedupes_and_stops_when_no_more(store) -> None:
    client = FakeClient(
        {
            1: ([_item("1"), _item("2")], True, 3),
            2: ([_item("2"), _item("3")], False, 3),
            3: ([_item("4")], False, 3),
        }
    )
    service = XianyuService(store, client)  # type: ignore[arg-type]
    result = asyncio.run(service.search(SearchQuery(keyword="测试", pages=3)))

    assert client.calls == [1, 2]
    assert result.pages_fetched == 2
    assert result.total == 3
    assert result.has_more is False
    assert [item.id for item in result.items] == ["1", "2", "3"]
    assert result.keyword == "测试"


def test_service_respects_page_limit_and_has_more(store) -> None:
    client = FakeClient(
        {
            1: ([_item("1")], True, 100),
            2: ([_item("2")], True, 100),
            3: ([_item("3")], True, 100),
        }
    )
    service = XianyuService(store, client)  # type: ignore[arg-type]
    result = asyncio.run(service.search(SearchQuery(keyword="测试", page=1, pages=2, page_size=1)))

    assert client.calls == [1, 2]
    assert result.pages_fetched == 2
    assert result.has_more is True
    assert [item.id for item in result.items] == ["1", "2"]


def test_service_stops_on_empty_page(store) -> None:
    client = FakeClient({1: ([_item("1")], True, 10)})
    service = XianyuService(store, client)  # type: ignore[arg-type]
    result = asyncio.run(service.search(SearchQuery(keyword="测试", pages=5)))

    assert client.calls == [1, 2]
    assert result.items[0].id == "1"
    assert result.pages_fetched == 2


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1234567890123", "1234567890123"),
        ("https://www.goofish.com/item?id=1234567890123", "1234567890123"),
        (
            "https://www.goofish.com/item?id=1234567890123&spm=a21ybx.item.0.0",
            "1234567890123",
        ),
        ("www.goofish.com/item?id=1234567890123", "1234567890123"),
        ("https://m.goofish.com/item?id=1234567890123", "1234567890123"),
        ("https://www.goofish.com/item/1234567890123", "1234567890123"),
        ("item?id=1234567890123", "1234567890123"),
    ],
)
def test_normalize_item_id_accepts_id_and_links(raw: str, expected: str) -> None:
    assert normalize_item_id(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "abc",
        "123",
        "https://example.com/item?id=1234567890123",
        "https://www.goofish.com/personal?userId=123456789",
    ],
)
def test_normalize_item_id_rejects_invalid_input(raw: str) -> None:
    with pytest.raises(InvalidItemIdError) as error:
        normalize_item_id(raw)
    assert error.value.code == "invalid_argument"


def _detail(item_id: str) -> ItemDetail:
    return ItemDetail(
        id=item_id,
        title=f"商品 {item_id}",
        url=f"https://www.goofish.com/item?id={item_id}",
        price=99.0,
        price_text="¥99",
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


class FakeDetailClient:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.fail_next = False

    async def get_item_detail(self, item_id: str) -> ItemDetail:
        self.calls.append(item_id)
        if self.fail_next:
            self.fail_next = False
            raise RiskControlError("RGV587")
        return _detail(item_id)

    async def aclose(self) -> None:
        pass


def test_service_detail_normalizes_url_and_caches(store) -> None:
    client = FakeDetailClient()
    service = XianyuService(store, client)  # type: ignore[arg-type]

    first = asyncio.run(service.get_detail("https://www.goofish.com/item?id=1234567890123"))
    second = asyncio.run(service.get_detail("1234567890123"))

    assert client.calls == ["1234567890123"]
    assert first.id == second.id == "1234567890123"
    assert second.title == "商品 1234567890123"


def test_service_detail_cache_expires(store) -> None:
    client = FakeDetailClient()
    service = XianyuService(store, client)  # type: ignore[arg-type]
    service.detail_cache_ttl = 0

    asyncio.run(service.get_detail("1234567890123"))
    asyncio.run(service.get_detail("1234567890123"))

    assert client.calls == ["1234567890123", "1234567890123"]


def test_service_detail_risk_triggers_cooldown(store) -> None:
    client = FakeDetailClient()
    client.fail_next = True
    service = XianyuService(store, client)  # type: ignore[arg-type]
    service.detail_risk_cooldown = 60

    with pytest.raises(RiskCooldownError) as first:
        asyncio.run(service.get_detail("1234567890123"))
    assert "1 分钟" in first.value.message
    assert client.calls == ["1234567890123"]

    # 冷却期内的再次调用直接返回冷却错误，不会访问网络。
    with pytest.raises(RiskCooldownError) as second:
        asyncio.run(service.get_detail("1234567890123"))
    assert "1 分钟" in second.value.message
    assert client.calls == ["1234567890123"]

    service.clear_detail_cooldown()
    detail = asyncio.run(service.get_detail("1234567890123"))
    assert detail.id == "1234567890123"
    assert client.calls == ["1234567890123", "1234567890123"]


def test_service_detail_cooldown_expires(store) -> None:
    client = FakeDetailClient()
    client.fail_next = True
    service = XianyuService(store, client)  # type: ignore[arg-type]
    service.detail_risk_cooldown = 0.01

    async def run():
        with pytest.raises(RiskCooldownError):
            await service.get_detail("1234567890123")
        await asyncio.sleep(0.02)
        return await service.get_detail("1234567890123")

    detail = asyncio.run(run())
    assert detail.id == "1234567890123"
    assert client.calls == ["1234567890123", "1234567890123"]


def test_service_detail_cache_can_hold_captured_detail(store) -> None:
    client = FakeDetailClient()
    service = XianyuService(store, client)  # type: ignore[arg-type]
    service.cache_detail(_detail("55555"))

    detail = asyncio.run(service.get_detail("55555"))

    assert detail.id == "55555"
    assert client.calls == []


def test_service_detail_requires_login_without_touching_network(empty_store) -> None:
    client = FakeDetailClient()
    service = XianyuService(empty_store, client)  # type: ignore[arg-type]

    with pytest.raises(NotLoggedInError):
        asyncio.run(service.get_detail("1234567890123"))
    assert client.calls == []
