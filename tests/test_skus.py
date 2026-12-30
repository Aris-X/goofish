from __future__ import annotations

import asyncio
import json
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
from xianyu_crawler.models import ItemSkusResult
from xianyu_crawler.parser import (
    APP_KEY,
    SKU_SELECTOR_API,
    SKU_SELECTOR_VERSION,
    build_sku_selector_data,
    parse_sku_selector_response,
)
from xianyu_crawler.service import XianyuService


def test_build_sku_selector_data_validates_item_id() -> None:
    assert build_sku_selector_data("1122334455667") == {"itemId": "1122334455667"}
    with pytest.raises(ValueError, match="商品 ID"):
        build_sku_selector_data("not-an-id")


def test_parse_sku_selector_returns_variant_prices_and_stock(sku_payload) -> None:
    result = parse_sku_selector_response(
        sku_payload,
        item_id="1122334455667",
        elapsed_ms=15,
    )

    assert result.item_id == "1122334455667"
    assert result.has_multi_sku is True
    assert result.variant_count == 3
    assert result.elapsed_ms == 15
    assert len(result.specifications) == 1
    specification = result.specifications[0]
    assert specification.id == "spec-style"
    assert specification.name == "款式"
    assert [(option.id, option.value) for option in specification.options] == [
        ("opt-cpu", "酷睿I5-4570"),
        ("opt-board", "技嘉B85M-D3H"),
        ("opt-combo", "CPU+主板"),
    ]

    assert [variant.sku_id for variant in result.variants] == [
        "sku-cpu",
        "sku-board",
        "sku-combo",
    ]
    cpu, board, combo = result.variants
    assert cpu.options == {"款式": "酷睿I5-4570"}
    assert cpu.price == 80.0
    assert cpu.price_text == "¥80"
    assert cpu.stock == 2
    assert cpu.available is True
    assert cpu.image_url == "https://img.alicdn.com/cpu.jpg"
    assert cpu.promotion_label == "限时价"
    assert cpu.step_payment_price == 10.0

    assert board.options == {"款式": "技嘉B85M-D3H"}
    assert board.price == 120.0
    assert board.stock == 0
    assert board.available is False
    assert board.image_url == "https://img.alicdn.com/board.jpg"

    assert combo.options == {"款式": "CPU+主板"}
    assert combo.price == 199.0
    assert combo.stock == 1
    assert combo.available is True
    assert combo.step_payment_price == 20.0

    assert result.default_sku_id == "sku-cpu"
    assert result.available_count == 2
    assert result.out_of_stock_count == 1
    assert result.unknown_stock_count == 0
    assert result.quantity_adjust is False
    assert any("标题、主图和标价" in note for note in result.notes)
    assert any("库存为 0" in note for note in result.notes)
    assert any("80" in note and "199" in note for note in result.notes)
    assert any("每次最多购买 1 件" in note for note in result.notes)


def test_parse_sku_selector_handles_multiple_specifications_and_unknown_stock() -> None:
    result = parse_sku_selector_response(
        {
            "data": {
                "components": [
                    {
                        "render": "specificationInfo",
                        "data": [
                            {
                                "specificationId": "colour",
                                "specificationName": "颜色",
                                "specificationList": [
                                    {"id": "red", "value": "红"},
                                    {"id": "blue", "value": "蓝"},
                                ],
                            },
                            {
                                "specificationId": "condition",
                                "specificationName": "成色",
                                "specificationList": [
                                    {"id": "new", "value": "全新"},
                                    {"id": "used", "value": "二手"},
                                ],
                            },
                        ],
                    }
                ],
                "skuInfo": {
                    "blue#used": {
                        "skuId": "blue-used",
                        "quantity": "0",
                        "skuPrice": "90",
                    },
                    "red#used": {
                        "skuId": "red-used",
                        "quantity": None,
                        "skuPrice": "95",
                    },
                    "red#new": {
                        "skuId": "red-new",
                        "quantity": "1",
                        "skuPrice": "100",
                    },
                },
            }
        },
        item_id="1234567890123",
    )

    assert [(variant.sku_id, variant.options) for variant in result.variants] == [
        ("red-new", {"颜色": "红", "成色": "全新"}),
        ("red-used", {"颜色": "红", "成色": "二手"}),
        ("blue-used", {"颜色": "蓝", "成色": "二手"}),
    ]
    assert result.default_sku_id == "red-new"
    assert result.available_count == 1
    assert result.out_of_stock_count == 1
    assert result.unknown_stock_count == 1
    assert result.quantity_adjust is None
    assert any("未返回可识别的库存数字" in note for note in result.notes)


def test_parse_sku_selector_rejects_malformed_or_empty_payloads() -> None:
    with pytest.raises(ValueError, match="data"):
        parse_sku_selector_response({}, item_id="1234567890123")
    with pytest.raises(ValueError, match="缺少款式信息"):
        parse_sku_selector_response({"data": {}}, item_id="1234567890123")


def test_sku_selector_request_uses_signature_and_post_body(store, sku_payload) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=sku_payload)

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            result = await client.get_item_skus("1122334455667")
        finally:
            await client.aclose()

        request = captured[0]
        form = parse_qs(request.content.decode("utf-8"))
        data_json = form["data"][0]
        params = request.url.params

        assert request.method == "POST"
        assert request.url.path == f"/h5/{SKU_SELECTOR_API}/{SKU_SELECTOR_VERSION}/"
        assert params["api"] == SKU_SELECTOR_API
        assert params["v"] == SKU_SELECTOR_VERSION
        assert params["appKey"] == APP_KEY
        assert params["jsv"] == "2.7.2"
        assert params["type"] == "originaljson"
        assert params["accountSite"] == "xianyu"
        assert params["sessionOption"] == "AutoLoginOnly"
        assert params["spm_cnt"] == "a21ybx.item.0.0"
        assert "data" not in params
        assert json.loads(data_json) == {"itemId": "1122334455667"}
        assert params["sign"] == make_sign("aaaabbbbccccdddd", params["t"], data_json)
        assert request.headers["referer"] == "https://www.goofish.com/"
        cookie_header = request.headers["cookie"]
        assert "_m_h5_tk=aaaabbbbccccdddd_1234567890" in cookie_header
        assert "unb=2200000001" in cookie_header

        assert result.has_multi_sku is True
        assert result.default_sku_id == "sku-cpu"
        assert result.variants[0].price == 80.0

    asyncio.run(run())


def test_sku_selector_non_multi_is_normal_result(store) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "ret": ["FAIL_BIZ_ITEM_NOT_MULTI_SKU_ERROR::不是多SKU商品"],
                "data": {},
            },
        )

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            result = await client.get_item_skus("1122334455667")
        finally:
            await client.aclose()
        assert calls == 1
        assert result.has_multi_sku is False
        assert result.variants == []
        assert result.variant_count == 0
        assert result.available_count is None
        assert result.out_of_stock_count is None
        assert result.unknown_stock_count is None
        assert any("唯一款式" in note for note in result.notes)

    asyncio.run(run())


def test_sku_selector_without_login_does_not_touch_network(empty_store) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    async def run() -> None:
        client = XianyuClient(empty_store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(NotLoggedInError):
                await client.get_item_skus("1122334455667")
        finally:
            await client.aclose()
        assert calls == 0

    asyncio.run(run())


def test_sku_selector_risk_control_is_not_retried(store) -> None:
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
            with pytest.raises(RiskControlError, match="款式查询"):
                await client.get_item_skus("1122334455667")
        finally:
            await client.aclose()
        assert calls == 1

    asyncio.run(run())


class FakeSkuClient:
    def __init__(self, result: ItemSkusResult, *, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[str] = []
        self.closed = False

    async def get_item_skus(self, item_id: str) -> ItemSkusResult:
        self.calls.append(item_id)
        if self.error is not None:
            raise self.error
        return self.result.model_copy(update={"item_id": item_id})

    async def aclose(self) -> None:
        self.closed = True


async def test_service_caches_sku_results(store, sku_payload) -> None:
    result = parse_sku_selector_response(sku_payload, item_id="1122334455667")
    fake = FakeSkuClient(result)
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    try:
        first = await service.get_item_skus("1122334455667")
        second = await service.get_item_skus("https://www.goofish.com/item?id=1122334455667")
        third = await service.get_item_skus("1234567890123")
    finally:
        await service.aclose()

    assert first is second
    assert third.item_id == "1234567890123"
    assert fake.calls == ["1122334455667", "1234567890123"]
    assert fake.closed is True


async def test_service_sku_cooldown_blocks_repeated_requests(store, sku_payload) -> None:
    result = parse_sku_selector_response(sku_payload, item_id="1122334455667")
    fake = FakeSkuClient(result, error=RiskControlError("RGV587"))
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    try:
        with pytest.raises(RiskCooldownError, match="款式查询已暂停"):
            await service.get_item_skus("1122334455667")
        with pytest.raises(RiskCooldownError, match="款式查询已暂停"):
            await service.get_item_skus("1122334455667")
        assert fake.calls == ["1122334455667"]
    finally:
        await service.aclose()


async def test_service_sku_validation_and_login(store, empty_store, sku_payload) -> None:
    result = parse_sku_selector_response(sku_payload, item_id="1122334455667")
    fake = FakeSkuClient(result)
    service = XianyuService(store, fake)  # type: ignore[arg-type]
    try:
        with pytest.raises(InvalidItemIdError):
            await service.get_item_skus("not-an-id")
        assert fake.calls == []
    finally:
        await service.aclose()

    fake_empty = FakeSkuClient(result)
    service_empty = XianyuService(empty_store, fake_empty)  # type: ignore[arg-type]
    try:
        with pytest.raises(NotLoggedInError):
            await service_empty.get_item_skus("1122334455667")
        assert fake_empty.calls == []
    finally:
        await service_empty.aclose()
