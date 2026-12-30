from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import pytest

from xianyu_crawler.client import XianyuClient, make_sign
from xianyu_crawler.exceptions import (
    InvalidItemIdError,
    NotLoggedInError,
    RiskControlError,
    RiskCooldownError,
)
from xianyu_crawler.models import SellerReviewsResult
from xianyu_crawler.parser import (
    APP_KEY,
    RATE_LIST_API,
    RATE_LIST_VERSION,
    build_rate_list_data,
    parse_rate_list_response,
)
from xianyu_crawler.service import XianyuService


def test_build_rate_list_data_maps_filters_and_validates_arguments() -> None:
    assert build_rate_list_data("2200000001") == {
        "rateType": 0,
        "ratedUid": "2200000001",
        "raterType": 0,
        "rowsPerPage": 20,
        "pageNumber": 1,
        "foldFlag": 0,
        "fishAdCode": "330110",
        "extraTag": "",
    }
    assert build_rate_list_data("2200000001", page=2, page_size=5)["pageNumber"] == 2
    assert build_rate_list_data("2200000001", page=2, page_size=5)["rowsPerPage"] == 5
    assert build_rate_list_data("2200000001", review_filter="positive")["rateType"] == 1
    assert build_rate_list_data("2200000001", review_filter="negative")["rateType"] == 2

    with pytest.raises(ValueError, match="卖家 ID"):
        build_rate_list_data("not-a-seller")
    with pytest.raises(ValueError, match="评价筛选"):
        build_rate_list_data("2200000001", review_filter="with_images")
    with pytest.raises(ValueError, match="page"):
        build_rate_list_data("2200000001", page=0)
    with pytest.raises(ValueError, match="page_size"):
        build_rate_list_data("2200000001", page_size=21)


def test_parse_rate_list_returns_public_review_fields_only(rate_payload) -> None:
    result = parse_rate_list_response(
        rate_payload,
        seller_id="2200000001",
        page=1,
        page_size=20,
        elapsed_ms=120,
    )

    assert result.seller_id == "2200000001"
    assert result.filter == "all"
    assert result.total == 3
    assert result.returned == 2
    assert result.has_more is True
    assert result.elapsed_ms == 120
    assert [(tab.name, tab.type, tab.count) for tab in result.tabs] == [
        ("全部", 0, None),
        ("好评", 1, 2),
        ("有图", 3, 1),
    ]
    assert [review.id for review in result.reviews] == ["9001", "9002"]

    negative = result.reviews[0]
    assert negative.rating == "negative"
    assert negative.rate_code == 0
    assert negative.role == "buyer"
    assert negative.content == "描述不符，有瑕疵\n和划痕 & 污渍"
    assert negative.created_at == "2026-12-06 14:24:08"
    assert negative.tags == ["买家"]
    assert negative.images == [
        "https://img.alicdn.com/review-1.jpg",
        "https://img.alicdn.com/review-2.jpg",
    ]
    assert negative.item_id == "1234567890123"
    assert [(dim.tag, dim.description) for dim in negative.dimensions] == [
        ("描述相符", "较差"),
        ("沟通体验", "一般"),
    ]
    assert [(append.label, append.content, append.images) for append in negative.append_reviews] == [
        (
            "3 天后追评",
            "卖家仍未处理",
            ["https://img.alicdn.com/append-1.jpg"],
        )
    ]
    assert negative.follow_up is not None
    assert negative.follow_up.content == "已联系买家处理"
    assert negative.follow_up.role == "seller"
    assert negative.follow_up.created_at == "2026-12-07 10:00:00"
    assert negative.follow_up.images == ["https://img.alicdn.com/reply-1.jpg"]

    positive = result.reviews[1]
    assert positive.rating == "positive"
    assert positive.role == "seller"
    assert positive.content == "沟通顺畅，发货很快"
    assert positive.tags == ["卖家"]

    serialized = json.dumps(result.model_dump(mode="json"), ensure_ascii=False)
    for secret in (
        "SECRET_NICK",
        "SECRET_AVATAR",
        "SECRET_IP",
        "SECRET_REPLIER",
        "raterUserNick",
        "raterHeadImg",
        "ipAddress",
    ):
        assert secret not in serialized


def test_parse_rate_list_applies_filter_and_boolean_next_page(rate_payload) -> None:
    negative = parse_rate_list_response(
        rate_payload,
        seller_id="2200000001",
        page=1,
        page_size=20,
        review_filter="negative",
    )
    positive = parse_rate_list_response(
        rate_payload,
        seller_id="2200000001",
        page=1,
        page_size=20,
        review_filter="positive",
    )
    assert negative.filter == "negative"
    assert [review.id for review in negative.reviews] == ["9001"]
    assert positive.filter == "positive"
    assert [review.id for review in positive.reviews] == ["9002"]

    last_page = parse_rate_list_response(
        {
            "data": {
                "cardList": [],
                "nextPage": "false",
                "totalCount": 0,
                "rateTabDOList": [],
            }
        },
        seller_id="2200000001",
        page=3,
        page_size=20,
    )
    assert last_page.has_more is False
    assert last_page.reviews == []
    assert last_page.total == 0

    with pytest.raises(ValueError, match="data"):
        parse_rate_list_response({}, seller_id="2200000001", page=1, page_size=20)


def test_seller_reviews_request_uses_signature_and_filter(store, rate_payload) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=rate_payload)

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            result = await client.get_seller_reviews(
                "2200000001",
                page=2,
                page_size=5,
                review_filter="negative",
            )
        finally:
            await client.aclose()

        request = captured[0]
        form = parse_qs(request.content.decode("utf-8"))
        data_json = form["data"][0]
        data = json.loads(data_json)
        params = request.url.params

        assert request.method == "POST"
        assert request.url.path == f"/h5/{RATE_LIST_API}/{RATE_LIST_VERSION}/"
        assert params["api"] == RATE_LIST_API
        assert params["v"] == RATE_LIST_VERSION
        assert params["appKey"] == APP_KEY
        assert params["jsv"] == "2.7.2"
        assert params["type"] == "originaljson"
        assert params["accountSite"] == "xianyu"
        assert params["sessionOption"] == "AutoLoginOnly"
        assert params["spm_cnt"] == "a21ybx.personal.0.0"
        assert "data" not in params
        assert data == {
            "rateType": 2,
            "ratedUid": "2200000001",
            "raterType": 0,
            "rowsPerPage": 5,
            "pageNumber": 2,
            "foldFlag": 0,
            "fishAdCode": "330110",
            "extraTag": "",
        }
        assert params["sign"] == make_sign("aaaabbbbccccdddd", params["t"], data_json)
        assert request.headers["referer"] == "https://www.goofish.com/"
        cookie_header = request.headers["cookie"]
        assert "_m_h5_tk=aaaabbbbccccdddd_1234567890" in cookie_header
        assert "unb=2200000001" in cookie_header

        assert result.seller_id == "2200000001"
        assert result.page == 2
        assert result.page_size == 5
        assert [review.id for review in result.reviews] == ["9001"]

    asyncio.run(run())


def test_seller_reviews_without_login_does_not_touch_network(empty_store) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    async def run() -> None:
        client = XianyuClient(empty_store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(NotLoggedInError):
                await client.get_seller_reviews("2200000001")
        finally:
            await client.aclose()
        assert calls == 0

    asyncio.run(run())


def test_seller_reviews_risk_control_is_not_retried(store) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"ret": ["RGV587_ERROR::SM::被挤爆啦"], "data": {}},
        )

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(RiskControlError, match="暂停评价查询"):
                await client.get_seller_reviews("2200000001")
        finally:
            await client.aclose()
        assert calls == 1

    asyncio.run(run())


class FakeReviewClient:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, object]] = []
        self.closed = False

    async def get_seller_reviews(
        self,
        seller_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
        review_filter: str = "all",
    ) -> SellerReviewsResult:
        self.calls.append(
            {
                "seller_id": seller_id,
                "page": page,
                "page_size": page_size,
                "review_filter": review_filter,
            }
        )
        if self.error is not None:
            raise self.error
        return SellerReviewsResult(
            seller_id=seller_id,
            filter=review_filter,  # type: ignore[arg-type]
            page=page,
            page_size=page_size,
            total=1,
            returned=1,
            reviews=[],
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    async def aclose(self) -> None:
        self.closed = True


async def test_service_caches_and_separates_review_filters(store) -> None:
    fake = FakeReviewClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    try:
        first = await service.get_seller_reviews("2200000001", page_size=10)
        second = await service.get_seller_reviews("2200000001", page_size=10)
        negative = await service.get_seller_reviews(
            "2200000001",
            page_size=10,
            review_filter="negative",
        )
        assert first is second
        assert negative.filter == "negative"
        assert [call["review_filter"] for call in fake.calls] == ["all", "negative"]
        assert all(call["seller_id"] == "2200000001" for call in fake.calls)
        assert all(call["page_size"] == 10 for call in fake.calls)
    finally:
        await service.aclose()
    assert fake.closed is True


async def test_service_review_cooldown_blocks_repeated_requests(store) -> None:
    fake = FakeReviewClient(error=RiskControlError("RGV587"))
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    try:
        with pytest.raises(RiskCooldownError, match="评价请求已暂停"):
            await service.get_seller_reviews("2200000001")
        with pytest.raises(RiskCooldownError, match="评价请求已暂停"):
            await service.get_seller_reviews("2200000001")
        assert len(fake.calls) == 1
    finally:
        await service.aclose()


async def test_service_validates_review_arguments_before_network(store) -> None:
    fake = FakeReviewClient()
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    try:
        with pytest.raises(InvalidItemIdError):
            await service.get_seller_reviews("seller")
        with pytest.raises(ValueError, match="评价筛选"):
            await service.get_seller_reviews("2200000001", review_filter="unknown")
        with pytest.raises(ValueError, match="page"):
            await service.get_seller_reviews("2200000001", page=101)
        assert fake.calls == []
    finally:
        await service.aclose()


async def test_service_reviews_require_login(empty_store) -> None:
    fake = FakeReviewClient()
    service = XianyuService(empty_store, fake)  # type: ignore[arg-type]
    try:
        with pytest.raises(NotLoggedInError):
            await service.get_seller_reviews("2200000001")
        assert fake.calls == []
    finally:
        await service.aclose()
