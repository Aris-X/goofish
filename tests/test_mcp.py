from __future__ import annotations

import base64
import json
from datetime import UTC, datetime

from xianyu_crawler.exceptions import ItemNotFoundError, RiskControlError
from xianyu_crawler.images import DownloadedImage
from xianyu_crawler.mcp_server import build_mcp_server
from xianyu_crawler.models import (
    DetailImage,
    Item,
    ItemAttribute,
    ItemDetail,
    ItemSkusResult,
    ReviewTab,
    SearchQuery,
    SearchResult,
    SellerInfo,
    SellerReview,
    SellerReviewsResult,
    SkuOption,
    SkuSpecification,
    SkuVariant,
)
from xianyu_crawler.service import XianyuService


def _tool_payload(result) -> dict:
    text = result.content[0].text
    return json.loads(text)


async def test_mcp_exposes_expected_tools(empty_store) -> None:
    service = XianyuService(empty_store)
    server = build_mcp_server(service)
    try:
        tools = await server.list_tools()
        names = {tool.name for tool in tools}
        assert names == {
            "get_login_status",
            "search_items",
            "crawl_items",
            "get_item_detail",
            "get_item_skus",
            "get_item_details",
            "compare_items",
            "get_seller_reviews",
            "get_item_image",
        }
    finally:
        await service.aclose()


async def test_mcp_reports_not_logged_in(empty_store) -> None:
    service = XianyuService(empty_store)
    server = build_mcp_server(service)
    try:
        status = _tool_payload(await server.call_tool("get_login_status", {}))
        assert status["ok"] is False
        assert status["session"]["authenticated"] is False
        assert "hint" in status

        search = _tool_payload(await server.call_tool("search_items", {"keyword": "iPhone"}))
        assert search == {
            "ok": False,
            "error": {
                "code": "not_logged_in",
                "message": "尚未登录闲鱼。请先在 GUI 中登录，或导入有效的登录 Cookie。",
            },
        }

        detail = _tool_payload(await server.call_tool("get_item_detail", {"item_id": "1234567890123"}))
        assert detail["ok"] is False
        assert detail["error"]["code"] == "not_logged_in"

        batch = _tool_payload(await server.call_tool("get_item_details", {"item_ids": ["1234567890123"]}))
        assert batch["ok"] is False
        assert batch["error"]["code"] == "not_logged_in"

        compare = _tool_payload(
            await server.call_tool(
                "compare_items",
                {"item_ids": ["1234567890123", "1234567890124"]},
            )
        )
        assert compare["ok"] is False
        assert compare["error"]["code"] == "not_logged_in"

        reviews = _tool_payload(await server.call_tool("get_seller_reviews", {"seller_id": "2200000001"}))
        assert reviews["ok"] is False
        assert reviews["error"]["code"] == "not_logged_in"

        image = _tool_payload(await server.call_tool("get_item_image", {"item_id": "1234567890123"}))
        assert image["ok"] is False
        assert image["error"]["code"] == "not_logged_in"

        skus = _tool_payload(await server.call_tool("get_item_skus", {"item_id": "1234567890123"}))
        assert skus["ok"] is False
        assert skus["error"]["code"] == "not_logged_in"
    finally:
        await service.aclose()


class FakeClient:
    def __init__(self, details: dict[str, ItemDetail] | None = None) -> None:
        self.calls = 0
        self.detail_calls: list[str] = []
        self.details = details or {}
        self.review_calls: list[dict[str, object]] = []
        self.review_error: Exception | None = None
        self.sku_calls: list[str] = []
        self.sku_error: Exception | None = None
        self.has_multi_sku = True

    async def search_page(self, query: SearchQuery) -> SearchResult:
        self.calls += 1
        return SearchResult(
            keyword=query.keyword,
            page=query.page,
            page_size=query.page_size,
            total=2,
            has_more=query.page < 2,
            items=[
                Item(
                    id=str(query.page),
                    title=f"结果 {query.page}",
                    price=12.5,
                    price_text="¥12.50",
                    url=f"https://www.goofish.com/item?id={query.page}",
                )
            ],
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    async def get_item_detail(self, item_id: str) -> ItemDetail:
        self.detail_calls.append(item_id)
        if item_id == "99999999999":
            raise ItemNotFoundError("商品不存在或已被删除。")
        if item_id == "88888888888":
            raise RiskControlError("RGV587")
        if item_id in self.details:
            return self.details[item_id]
        return ItemDetail(
            id=item_id,
            title="商品详情",
            url=f"https://www.goofish.com/item?id={item_id}",
            price=10.0,
            price_text="¥10",
            tags=["验货宝"],
            seller=SellerInfo(nick="卖家", id="2200000001", extra={"seller_extra": True}),
            extra={"item": {"source": "fixture"}},
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    async def get_seller_reviews(
        self,
        seller_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
        review_filter: str = "all",
    ) -> SellerReviewsResult:
        self.review_calls.append(
            {
                "seller_id": seller_id,
                "page": page,
                "page_size": page_size,
                "review_filter": review_filter,
            }
        )
        if self.review_error is not None:
            raise self.review_error
        negative = review_filter == "negative"
        return SellerReviewsResult(
            seller_id=seller_id,
            filter=review_filter,  # type: ignore[arg-type]
            page=page,
            page_size=page_size,
            total=5,
            returned=1,
            has_more=page * page_size < 5,
            reviews=[
                SellerReview(
                    id="review-1",
                    rating="negative" if negative else "positive",
                    rate_code=0 if negative else 1,
                    content="公开评价内容",
                    created_at="2026-01-01 10:00:00",
                    role="buyer",
                    tags=["买家"],
                    item_id="11111",
                )
            ],
            tabs=[
                ReviewTab(name="全部", type=0),
                ReviewTab(name="差评", type=2, count=1),
            ],
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    async def get_item_skus(self, item_id: str) -> ItemSkusResult:
        self.sku_calls.append(item_id)
        if self.sku_error is not None:
            raise self.sku_error
        if not self.has_multi_sku:
            return ItemSkusResult(
                item_id=item_id,
                has_multi_sku=False,
                notes=["该商品未检测到多款式。"],
                fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        return ItemSkusResult(
            item_id=item_id,
            has_multi_sku=True,
            variant_count=3,
            specifications=[
                SkuSpecification(
                    id="spec-style",
                    name="款式",
                    options=[
                        SkuOption(id="opt-cpu", value="酷睿I5-4570"),
                        SkuOption(id="opt-board", value="技嘉B85M-D3H"),
                        SkuOption(id="opt-combo", value="CPU+主板"),
                    ],
                )
            ],
            variants=[
                SkuVariant(
                    sku_id="sku-cpu",
                    options={"款式": "酷睿I5-4570"},
                    price=80.0,
                    price_text="¥80",
                    stock=2,
                    available=True,
                ),
                SkuVariant(
                    sku_id="sku-board",
                    options={"款式": "技嘉B85M-D3H"},
                    price=120.0,
                    price_text="¥120",
                    stock=0,
                    available=False,
                ),
                SkuVariant(
                    sku_id="sku-combo",
                    options={"款式": "CPU+主板"},
                    price=199.0,
                    price_text="¥199",
                    stock=1,
                    available=True,
                ),
            ],
            default_sku_id="sku-cpu",
            available_count=2,
            out_of_stock_count=1,
            unknown_stock_count=0,
            quantity_adjust=False,
            notes=["页面标题、主图和标价可能只对应其中某一款。"],
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    async def aclose(self) -> None:
        pass


async def test_mcp_search_and_crawl_return_structured_results(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        status = _tool_payload(await server.call_tool("get_login_status", {}))
        assert status["ok"] is True
        assert status["session"]["authenticated"] is True

        search = _tool_payload(await server.call_tool("search_items", {"keyword": "键盘"}))
        assert search["ok"] is True
        assert search["keyword"] == "键盘"
        assert search["items"][0]["title"] == "结果 1"
        assert "raw" not in search["items"][0]
        assert search["insights"]["sample_size"] == 1
        assert search["insights"]["price"]["median"] == 12.5
        assert search["insights"]["based_on"] == "returned_items"

        crawl = _tool_payload(
            await server.call_tool(
                "crawl_items",
                {"keyword": "键盘", "pages": 2, "max_items": 1},
            )
        )
        assert crawl["ok"] is True
        assert crawl["returned"] == 1
        assert crawl["truncated"] is True
        assert len(crawl["items"]) == 1
        assert crawl["insights"]["sample_size"] == 1
        assert crawl["insights"]["truncated"] is True
    finally:
        await service.aclose()


async def test_mcp_invalid_arguments_return_structured_error(store) -> None:
    service = XianyuService(store, FakeClient())  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(await server.call_tool("search_items", {"keyword": "键盘", "page": 0}))
        assert result["ok"] is False
        assert result["error"]["code"] == "invalid_argument"
    finally:
        await service.aclose()


async def test_mcp_item_detail_returns_structured_detail(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(
            await server.call_tool(
                "get_item_detail",
                {"item_id": "https://www.goofish.com/item?id=1234567890123"},
            )
        )
    finally:
        await service.aclose()

    assert result["ok"] is True
    item = result["item"]
    assert item["id"] == "1234567890123"
    assert item["title"] == "商品详情"
    assert item["url"] == "https://www.goofish.com/item?id=1234567890123"
    assert item["price"] == 10.0
    assert item["tags"] == ["验货宝"]
    assert item["seller"]["nick"] == "卖家"
    assert result["insights"]["description_chars"] == 0
    assert "description" in result["insights"]["missing_fields"]
    assert item["extra"] == {"item": {"source": "fixture"}}
    assert "cookie" not in json.dumps(result).lower()
    assert fake.detail_calls == ["1234567890123"]


async def test_mcp_item_detail_maps_errors(store) -> None:
    service = XianyuService(store, FakeClient())  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        invalid = _tool_payload(await server.call_tool("get_item_detail", {"item_id": "no-such-id"}))
        missing = _tool_payload(await server.call_tool("get_item_detail", {"item_id": "99999999999"}))
        risk = _tool_payload(await server.call_tool("get_item_detail", {"item_id": "88888888888"}))
    finally:
        await service.aclose()

    assert invalid["ok"] is False
    assert invalid["error"]["code"] == "invalid_argument"
    assert missing["ok"] is False
    assert missing["error"]["code"] == "item_not_found"
    assert risk["ok"] is False
    assert risk["error"]["code"] == "risk_cooldown"


async def test_mcp_item_skus_returns_variants_and_stock(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(await server.call_tool("get_item_skus", {"item_id": "1122334455667"}))
        invalid = _tool_payload(await server.call_tool("get_item_skus", {"item_id": "not-an-id"}))
    finally:
        await service.aclose()

    assert result["ok"] is True
    assert result["has_multi_sku"] is True
    assert result["variant_count"] == 3
    assert result["default_sku_id"] == "sku-cpu"
    assert result["available_count"] == 2
    assert result["out_of_stock_count"] == 1
    assert result["specifications"][0]["name"] == "款式"
    assert [variant["sku_id"] for variant in result["variants"]] == [
        "sku-cpu",
        "sku-board",
        "sku-combo",
    ]
    assert result["variants"][0]["options"] == {"款式": "酷睿I5-4570"}
    assert result["variants"][0]["price"] == 80.0
    assert result["variants"][1]["available"] is False
    assert result["variants"][1]["stock"] == 0
    assert any("标题" in note for note in result["notes"])
    assert fake.sku_calls == ["1122334455667"]

    assert invalid["ok"] is False
    assert invalid["error"]["code"] == "invalid_argument"


async def test_mcp_item_skus_non_multi_is_normal_result(store) -> None:
    fake = FakeClient()
    fake.has_multi_sku = False
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(await server.call_tool("get_item_skus", {"item_id": "1122334455667"}))
    finally:
        await service.aclose()

    assert result["ok"] is True
    assert result["has_multi_sku"] is False
    assert result["variants"] == []
    assert result["available_count"] is None
    assert any("多款式" in note for note in result["notes"])


async def test_mcp_batch_details_dedupes_hides_raw_extra_and_uses_cache(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        first = _tool_payload(
            await server.call_tool(
                "get_item_details",
                {
                    "item_ids": [
                        "11111",
                        "https://www.goofish.com/item?id=11111",
                        "22222",
                    ],
                    "include_extra": False,
                },
            )
        )
        second = _tool_payload(await server.call_tool("get_item_details", {"item_ids": ["11111"]}))
    finally:
        await service.aclose()

    assert first["ok"] is True
    assert first["requested"] == 3
    assert first["returned"] == 2
    assert [entry["item"]["id"] for entry in first["items"]] == ["11111", "22222"]
    assert "extra" not in first["items"][0]["item"]
    assert "extra" not in first["items"][0]["item"]["seller"]
    assert first["items"][0]["insights"]["price"]["current"] == 10.0
    assert first["failures"] == []
    assert first["stopped"] is None
    assert second["ok"] is True
    assert fake.detail_calls == ["11111", "22222"]
    assert "cookie" not in json.dumps(first).lower()


async def test_mcp_batch_details_can_include_extra(store) -> None:
    service = XianyuService(store, FakeClient())  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(
            await server.call_tool(
                "get_item_details",
                {"item_ids": ["11111"], "include_extra": True},
            )
        )
    finally:
        await service.aclose()

    assert result["items"][0]["item"]["extra"] == {"item": {"source": "fixture"}}
    assert result["items"][0]["item"]["seller"]["extra"] == {"seller_extra": True}


async def test_mcp_batch_details_keeps_partial_successes(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(
            await server.call_tool(
                "get_item_details",
                {"item_ids": ["11111", "bad-id", "99999999999"]},
            )
        )
    finally:
        await service.aclose()

    assert result["ok"] is True
    assert result["returned"] == 1
    assert {failure["error"]["code"] for failure in result["failures"]} == {
        "invalid_argument",
        "item_not_found",
    }
    assert result["stopped"] is None
    assert fake.detail_calls == ["11111", "99999999999"]


async def test_mcp_batch_details_stops_remaining_requests_on_risk(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(
            await server.call_tool(
                "get_item_details",
                {"item_ids": ["11111", "88888888888", "22222"]},
            )
        )
    finally:
        await service.aclose()

    assert result["ok"] is True
    assert result["returned"] == 1
    assert result["stopped"]["reason"] == "risk_cooldown"
    assert result["stopped"]["remaining_ids"] == ["22222"]
    assert fake.detail_calls == ["11111", "88888888888"]


async def test_mcp_batch_details_returns_error_when_all_failed(store) -> None:
    service = XianyuService(store, FakeClient())  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(await server.call_tool("get_item_details", {"item_ids": ["99999999999"]}))
    finally:
        await service.aclose()

    assert result["ok"] is False
    assert result["error"]["code"] == "item_not_found"
    assert result["failures"][0]["item_id"] == "99999999999"
    assert result["stopped"] is None


async def test_mcp_batch_details_validates_item_limit(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        too_many = _tool_payload(
            await server.call_tool(
                "get_item_details",
                {"item_ids": [str(10000 + index) for index in range(11)]},
            )
        )
        empty = _tool_payload(await server.call_tool("get_item_details", {"item_ids": []}))
    finally:
        await service.aclose()

    assert too_many["ok"] is False
    assert too_many["error"]["code"] == "invalid_argument"
    assert empty["ok"] is False
    assert empty["error"]["code"] == "invalid_argument"
    assert fake.detail_calls == []


def _compare_detail(
    item_id: str,
    price: float | None,
    *,
    condition: str,
    attributes: list[tuple[str, str]],
    images: int,
) -> ItemDetail:
    return ItemDetail(
        id=item_id,
        title=f"商品 {item_id}",
        url=f"https://www.goofish.com/item?id={item_id}",
        price=price,
        condition=condition,
        attributes=[ItemAttribute(name=name, value=value) for name, value in attributes],
        images=[{"url": f"https://img.example.com/{item_id}-{index}.jpg"} for index in range(images)],
        seller=SellerInfo(nick=f"卖家{item_id}"),
        extra={"item": {"source": "fixture"}},
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


async def test_mcp_compare_items_returns_ranking_attributes_and_differences(store) -> None:
    details = {
        "11111": _compare_detail(
            "11111",
            100.0,
            condition="九成新",
            attributes=[("颜色", "黑"), ("容量", "256G")],
            images=2,
        ),
        "22222": _compare_detail(
            "22222",
            80.0,
            condition="九成新",
            attributes=[("颜色", "白"), ("保修", "有")],
            images=1,
        ),
    }
    details["11111"].seller.registered_days = 100
    fake = FakeClient(details)
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(await server.call_tool("compare_items", {"item_ids": ["11111", "22222"]}))
    finally:
        await service.aclose()

    assert result["ok"] is True
    assert [entry["item_id"] for entry in result["comparison"]["price"]["ranking"]] == [
        "22222",
        "11111",
    ]
    assert result["comparison"]["price"]["spread"]["difference"] == 20.0
    assert result["comparison"]["attributes"]["differing"] == ["颜色"]
    assert set(result["comparison"]["attributes"]["partial"]) == {"容量", "保修"}
    assert any("只在部分商品" in caveat for caveat in result["comparison"]["caveats"])
    assert "extra" not in result["items"][0]["item"]
    assert "cookie" not in json.dumps(result).lower()


async def test_mcp_compare_items_requires_two_successful_details(store) -> None:
    service = XianyuService(store, FakeClient())  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(
            await server.call_tool(
                "compare_items",
                {"item_ids": ["11111", "99999999999"]},
            )
        )
    finally:
        await service.aclose()

    assert result["ok"] is False
    assert result["error"]["code"] == "insufficient_items"
    assert result["failures"][0]["error"]["code"] == "item_not_found"


async def test_mcp_compare_items_surfaces_risk_stop(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = _tool_payload(
            await server.call_tool(
                "compare_items",
                {"item_ids": ["11111", "88888888888", "22222"]},
            )
        )
    finally:
        await service.aclose()

    assert result["ok"] is False
    assert result["error"]["code"] == "risk_cooldown"
    assert result["stopped"]["remaining_ids"] == ["22222"]
    assert fake.detail_calls == ["11111", "88888888888"]


async def test_mcp_compare_items_validates_count(store) -> None:
    service = XianyuService(store, FakeClient())  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        too_few = _tool_payload(await server.call_tool("compare_items", {"item_ids": ["11111"]}))
        too_many = _tool_payload(
            await server.call_tool(
                "compare_items",
                {"item_ids": [str(10000 + index) for index in range(6)]},
            )
        )
    finally:
        await service.aclose()

    assert too_few["ok"] is False
    assert too_few["error"]["code"] == "invalid_argument"
    assert too_many["ok"] is False
    assert too_many["error"]["code"] == "invalid_argument"


async def test_mcp_seller_reviews_supports_negative_filter_and_item_resolution(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        by_seller = _tool_payload(
            await server.call_tool(
                "get_seller_reviews",
                {
                    "seller_id": "2200000001",
                    "filter": "negative",
                    "page": 1,
                    "page_size": 5,
                },
            )
        )
        by_item = _tool_payload(
            await server.call_tool(
                "get_seller_reviews",
                {"item_id": "11111", "filter": "positive"},
            )
        )
    finally:
        await service.aclose()

    assert by_seller["ok"] is True
    assert by_seller["seller_id"] == "2200000001"
    assert by_seller["filter"] == "negative"
    assert by_seller["resolved_from"] == "seller_id"
    assert by_seller["tabs"] == [
        {"name": "全部", "type": 0, "count": None},
        {"name": "差评", "type": 2, "count": 1},
    ]
    assert by_seller["reviews"][0]["rating"] == "negative"
    assert by_seller["reviews"][0]["role"] == "buyer"
    assert "raterUserNick" not in by_seller["reviews"][0]
    assert "raterHeadImg" not in by_seller["reviews"][0]

    assert by_item["ok"] is True
    assert by_item["seller_id"] == "2200000001"
    assert by_item["resolved_from"] == "item_id"
    assert fake.detail_calls == ["11111"]
    assert fake.review_calls == [
        {
            "seller_id": "2200000001",
            "page": 1,
            "page_size": 5,
            "review_filter": "negative",
        },
        {
            "seller_id": "2200000001",
            "page": 1,
            "page_size": 20,
            "review_filter": "positive",
        },
    ]


async def test_mcp_seller_reviews_reports_validation_and_cooldown(store) -> None:
    fake = FakeClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        no_reference = _tool_payload(await server.call_tool("get_seller_reviews", {}))
        bad_filter = _tool_payload(
            await server.call_tool(
                "get_seller_reviews",
                {"seller_id": "2200000001", "filter": "with_images"},
            )
        )
        bad_page = _tool_payload(
            await server.call_tool(
                "get_seller_reviews",
                {"seller_id": "2200000001", "page_size": 21},
            )
        )
        assert fake.review_calls == []

        fake.review_error = RiskControlError("RGV587")
        first_risk = _tool_payload(
            await server.call_tool(
                "get_seller_reviews",
                {"seller_id": "2200000001", "page_size": 1},
            )
        )
        second_risk = _tool_payload(
            await server.call_tool(
                "get_seller_reviews",
                {"seller_id": "2200000001", "page_size": 2},
            )
        )
    finally:
        await service.aclose()

    assert no_reference["ok"] is False
    assert no_reference["error"]["code"] == "invalid_argument"
    assert bad_filter["ok"] is False
    assert bad_filter["error"]["code"] == "invalid_argument"
    assert bad_page["ok"] is False
    assert bad_page["error"]["code"] == "invalid_argument"
    assert first_risk["ok"] is False
    assert first_risk["error"]["code"] == "risk_cooldown"
    assert "评价请求已暂停" in first_risk["error"]["message"]
    assert second_risk["error"]["code"] == "risk_cooldown"
    assert len(fake.review_calls) == 1


async def test_mcp_item_image_returns_content_but_detail_stays_metadata_only(store) -> None:
    image_bytes = b"\xff\xd8\xff\xe0fake-mcp-image"
    detail = ItemDetail(
        id="1234567890123",
        title="带图片的商品",
        url="https://www.goofish.com/item?id=1234567890123",
        images=[
            DetailImage(url="http://img.alicdn.com/one.jpg", width=1000),
            DetailImage(url="http://img.alicdn.com/two.jpg", width=800),
        ],
        seller=SellerInfo(nick="卖家", id="2200000001"),
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    fake = FakeClient({"1234567890123": detail})
    loaded: list[str] = []

    async def loader(url: str) -> DownloadedImage:
        loaded.append(url)
        return DownloadedImage(
            url=url,
            fetch_url="https://img.alicdn.com/two.jpg_960x960q85.jpg",
            data=image_bytes,
            mime_type="image/jpeg",
            resized=True,
        )

    service = XianyuService(store, fake, image_loader=loader)  # type: ignore[arg-type]
    server = build_mcp_server(service)
    try:
        result = await server.call_tool(
            "get_item_image",
            {"item_id": "1234567890123", "index": 1},
        )
        metadata = json.loads(result.content[0].text)
        image_block = result.content[1]

        detail_result = _tool_payload(
            await server.call_tool(
                "get_item_detail",
                {"item_id": "1234567890123"},
            )
        )
        bad_index = _tool_payload(
            await server.call_tool(
                "get_item_image",
                {"item_id": "1234567890123", "index": 2},
            )
        )
    finally:
        await service.aclose()

    assert len(result.content) == 2
    assert result.content[0].type == "text"
    assert metadata["ok"] is True
    assert metadata["item_id"] == "1234567890123"
    assert metadata["title"] == "带图片的商品"
    assert metadata["index"] == 1
    assert metadata["image_count"] == 2
    assert metadata["image_url"] == "http://img.alicdn.com/two.jpg"
    assert metadata["mime_type"] == "image/jpeg"
    assert metadata["bytes"] == len(image_bytes)
    assert metadata["resized"] is True
    assert image_block.type == "image"
    assert image_block.mime_type == "image/jpeg"
    assert base64.b64decode(image_block.data) == image_bytes
    assert loaded == ["http://img.alicdn.com/two.jpg"]

    assert detail_result["ok"] is True
    detail_images = detail_result["item"]["images"]
    assert [image["url"] for image in detail_images] == [
        "http://img.alicdn.com/one.jpg",
        "http://img.alicdn.com/two.jpg",
    ]
    assert all("data" not in image for image in detail_images)
    assert "base64" not in json.dumps(detail_result)
    assert fake.detail_calls == ["1234567890123"]

    assert bad_index["ok"] is False
    assert bad_index["error"]["code"] == "invalid_argument"
    assert len(loaded) == 1
