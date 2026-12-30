from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs

import httpx
import pytest

from xianyu_crawler.client import DETAIL_URL, SEARCH_URL, XianyuClient, make_sign
from xianyu_crawler.exceptions import (
    ItemNotFoundError,
    NotLoggedInError,
    RiskControlError,
    SessionExpiredError,
)
from xianyu_crawler.models import SearchQuery
from xianyu_crawler.parser import (
    APP_KEY,
    DETAIL_API,
    DETAIL_VERSION,
    SEARCH_API,
    SEARCH_VERSION,
)


def _query(**overrides) -> SearchQuery:
    values = {
        "keyword": "iPhone",
        "page": 1,
        "pages": 1,
        "page_size": 2,
        "sort": "default",
    }
    values.update(overrides)
    return SearchQuery(**values)


def _body_data(request: httpx.Request) -> tuple[str, dict]:
    form = parse_qs(request.content.decode("utf-8"))
    data_json = form["data"][0]
    return data_json, json.loads(data_json)


def test_search_request_uses_signature_and_post_body(store, search_payload) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=search_payload)

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            result = await client.search_page(_query(page=2, sort="price_asc", min_price=100, max_price=5000))
        finally:
            await client.aclose()
        query = captured[0]
        data_json, data = _body_data(query)
        params = query.url.params

        assert query.method == "POST"
        assert str(query.url).startswith(SEARCH_URL)
        assert query.url.path == f"/h5/{SEARCH_API}/{SEARCH_VERSION}/"
        assert params["api"] == SEARCH_API
        assert params["v"] == SEARCH_VERSION
        assert params["appKey"] == APP_KEY
        assert params["jsv"] == "2.7.2"
        assert params["type"] == "originaljson"
        assert params["accountSite"] == "xianyu"
        assert params["sessionOption"] == "AutoLoginOnly"
        assert params["spm_cnt"] == "a21ybx.search.0.0"
        assert "data" not in params
        assert data["pageNumber"] == 2
        assert data["keyword"] == "iPhone"
        assert data["rowsPerPage"] == 2
        assert data["sortField"] == "price"
        assert data["sortValue"] == "asc"
        assert data["propValueStr"] == {"searchFilter": "priceRange:100,5000;"}
        assert params["sign"] == make_sign("aaaabbbbccccdddd", params["t"], data_json)
        assert query.headers["user-agent"] == "TestBrowser/1.0"
        assert query.headers["referer"] == "https://www.goofish.com/"
        cookie_header = query.headers["cookie"]
        assert "_m_h5_tk=aaaabbbbccccdddd_1234567890" in cookie_header
        assert "cookie2=cookie2-test" in cookie_header
        assert "unb=2200000001" in cookie_header

        assert result.page == 2
        assert result.total == 59
        assert [item.id for item in result.items] == ["111", "222"]

    asyncio.run(run())


def test_search_without_login_does_not_touch_network(empty_store) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    async def run() -> None:
        client = XianyuClient(empty_store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(NotLoggedInError):
                await client.search_page(_query())
        finally:
            await client.aclose()
        assert calls == 0

    asyncio.run(run())


def test_expired_token_retries_with_refreshed_cookie(store, search_payload) -> None:
    new_raw_token = "eeeeffffgggghhhh_9876543210"
    tokens_seen: list[str] = []
    cookie_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        token = params["sign"]
        token_used = "aaaabbbbccccdddd" if len(tokens_seen) == 0 else "eeeeffffgggghhhh"
        tokens_seen.append(token_used)
        cookie_headers.append(request.headers.get("cookie", ""))
        data_json, _ = _body_data(request)
        assert token == make_sign(token_used, params["t"], data_json)
        if len(tokens_seen) == 1:
            return httpx.Response(
                200,
                json={"ret": ["FAIL_SYS_TOKEN_EXOIRED::令牌过期"]},
                headers={
                    "set-cookie": (f"_m_h5_tk={new_raw_token}; Domain=h5api.m.goofish.com; Path=/; HttpOnly")
                },
            )
        return httpx.Response(200, json=search_payload)

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            result = await client.search_page(_query())
        finally:
            await client.aclose()

        assert len(tokens_seen) == 2
        assert tokens_seen == ["aaaabbbbccccdddd", "eeeeffffgggghhhh"]
        assert store.token == "eeeeffffgggghhhh"
        assert "_m_h5_tk=eeeeffffgggghhhh_9876543210" in cookie_headers[1]
        assert len(result.items) == 2

    asyncio.run(run())


def test_risk_control_is_not_retried(store) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "ret": ["RGV587_ERROR::SM::哎哟喂,被挤爆啦,请稍后重试!"],
                "data": {"url": "https://passport.goofish.com/mini_login.htm"},
            },
        )

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(RiskControlError, match="RGV587"):
                await client.search_page(_query())
        finally:
            await client.aclose()
        assert calls == 1

    asyncio.run(run())


def test_session_expired_raises_login_error(store) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ret": ["FAIL_SYS_SESSION_EXPIRED::Session过期"]})

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(SessionExpiredError):
                await client.search_page(_query())
        finally:
            await client.aclose()

    asyncio.run(run())


def test_unexpected_api_code_raises_clear_error(store) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ret": ["FAIL_BIZ_SOMETHING::后端异常"]})

    async def run() -> None:
        from xianyu_crawler.exceptions import XianyuApiError

        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(XianyuApiError, match="FAIL_BIZ_SOMETHING"):
                await client.search_page(_query())
        finally:
            await client.aclose()

    asyncio.run(run())


def test_detail_request_uses_api_specific_params(store, detail_payload) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=detail_payload)

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            detail = await client.get_item_detail("1234567890123")
        finally:
            await client.aclose()

        request = captured[0]
        data_json, data = _body_data(request)
        params = request.url.params

        assert str(request.url).startswith(DETAIL_URL)
        assert request.method == "POST"
        assert request.url.path == f"/h5/{DETAIL_API}/{DETAIL_VERSION}/"
        assert params["api"] == DETAIL_API
        assert params["v"] == DETAIL_VERSION
        assert params["appKey"] == APP_KEY
        assert params["jsv"] == "2.7.2"
        assert params["type"] == "originaljson"
        assert params["accountSite"] == "xianyu"
        assert params["sessionOption"] == "AutoLoginOnly"
        assert params["spm_cnt"] == "a21ybx.item.0.0"
        assert data == {"itemId": "1234567890123"}
        assert params["sign"] == make_sign("aaaabbbbccccdddd", params["t"], data_json)
        assert request.headers["referer"] == "https://www.goofish.com/"
        cookie_header = request.headers["cookie"]
        assert "_m_h5_tk=aaaabbbbccccdddd_1234567890" in cookie_header
        assert "unb=2200000001" in cookie_header

        assert detail.id == "1234567890123"
        assert detail.title == "iPhone 15 Pro 256G 国行 原色钛金属"
        assert detail.seller.nick == "测试卖家"

    asyncio.run(run())


def test_detail_without_login_does_not_touch_network(empty_store) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    async def run() -> None:
        client = XianyuClient(empty_store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(NotLoggedInError):
                await client.get_item_detail("1234567890123")
        finally:
            await client.aclose()
        assert calls == 0

    asyncio.run(run())


def test_detail_risk_control_is_not_retried(store) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "ret": ["FAIL_SYS_USER_VALIDATE", "RGV587_ERROR::SM::哎哟喂,被挤爆啦,请稍后重试"],
                "data": {"url": "https://passport.goofish.com/mini_login.htm"},
            },
        )

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(RiskControlError, match="商品详情接口.*RGV587"):
                await client.get_item_detail("1234567890123")
        finally:
            await client.aclose()
        assert calls == 1

    asyncio.run(run())


def test_detail_item_not_found_maps_to_specific_error(store) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"ret": ["FAIL_BIZ_ITEM_DEL_NOT_FOUND::宝贝不存在或已删除"]},
        )

    async def run() -> None:
        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(ItemNotFoundError) as error:
                await client.get_item_detail("1234567890123")
        finally:
            await client.aclose()
        assert error.value.code == "item_not_found"
        assert error.value.status_code == 404

    asyncio.run(run())


def test_detail_malformed_payload_raises_api_error(store) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ret": ["SUCCESS::调用成功"], "data": {}})

    async def run() -> None:
        from xianyu_crawler.exceptions import XianyuApiError

        client = XianyuClient(store, delay=0, transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(XianyuApiError, match="格式异常"):
                await client.get_item_detail("1234567890123")
        finally:
            await client.aclose()

    asyncio.run(run())
