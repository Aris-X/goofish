"""闲鱼 mtop 搜索客户端。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from .config import (
    REQUEST_DELAY_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    USER_AGENT,
    VERIFY_SSL,
)
from .exceptions import (
    ItemNotFoundError,
    NetworkError,
    NotLoggedInError,
    RiskControlError,
    SessionExpiredError,
    XianyuApiError,
)
from .models import ItemDetail, ItemSkusResult, SearchQuery, SearchResult, SellerReviewsResult
from .parser import (
    APP_KEY,
    DETAIL_API,
    DETAIL_VERSION,
    H5_JSV,
    RATE_LIST_API,
    RATE_LIST_VERSION,
    SEARCH_API,
    SEARCH_VERSION,
    SKU_NOT_MULTI_MARKER,
    SKU_SELECTOR_API,
    SKU_SELECTOR_VERSION,
    build_detail_data,
    build_rate_list_data,
    build_search_data,
    build_sku_selector_data,
    parse_item_detail,
    parse_rate_list_response,
    parse_search_response,
    parse_sku_selector_response,
)
from .session_store import SessionStore

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36"
)
SEARCH_URL = f"https://h5api.m.goofish.com/h5/{SEARCH_API}/{SEARCH_VERSION}/"
DETAIL_URL = f"https://h5api.m.goofish.com/h5/{DETAIL_API}/{DETAIL_VERSION}/"

TOKEN_RETRY_CODES = (
    "FAIL_SYS_TOKEN_EMPTY",
    "FAIL_SYS_TOKEN_EXOIRED",
    "FAIL_SYS_TOKEN_EXPIRED",
)
RISK_CODES = (
    "RGV587",
    "FAIL_SYS_USER_VALIDATE",
    "FAIL_SYS_ILLEGAL_ACCESS",
)
SESSION_CODES = (
    "FAIL_SYS_SESSION_EXPIRED",
    "FAIL_SYS_LOGIN",
    "FAIL_SYS_SESSION_INVALID",
)
ITEM_NOT_FOUND_MARKERS = (
    "FAIL_BIZ_ITEM_DEL_NOT_FOUND",
    "FAIL_BIZ_ITEM_NOT_FOUND",
    "商品不存在",
    "宝贝不存在",
)


def make_sign(token: str, timestamp: str | int, data_json: str, app_key: str = APP_KEY) -> str:
    """mtop H5 签名：md5(token&t&appKey&data)。"""

    material = f"{token}&{timestamp}&{app_key}&{data_json}"
    return hashlib.md5(material.encode("utf-8")).hexdigest()


class XianyuClient:
    """使用已保存的登录态调用闲鱼公开页面同款搜索接口。

    只复用用户自己浏览器登录得到的 Cookie；HTTP 客户端本身不处理验证码，
    详情风控由 GUI 的浏览器验证流程处理。
    """

    def __init__(
        self,
        store: SessionStore,
        *,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
        delay: float = REQUEST_DELAY_SECONDS,
        verify_ssl: bool = VERIFY_SSL,
        transport: httpx.AsyncBaseTransport | None = None,
        user_agent: str | None = None,
    ) -> None:
        self.store = store
        self.timeout = timeout
        self.delay = delay
        self.verify_ssl = verify_ssl
        self.transport = transport
        self._user_agent_override = user_agent or USER_AGENT
        self._client: httpx.AsyncClient | None = None
        self._client_revision = -1
        self._lock = asyncio.Lock()
        self._last_request_at = 0.0

    @property
    def user_agent(self) -> str:
        return self._user_agent_override or self.store.user_agent or DEFAULT_USER_AGENT

    async def search_page(self, query: SearchQuery) -> SearchResult:
        """抓取单页搜索结果。``query.pages`` 会被忽略，由 Service 负责翻页。"""

        data = build_search_data(
            query.keyword,
            page=query.page,
            page_size=query.page_size,
            sort=query.sort,
            min_price=query.min_price,
            max_price=query.max_price,
        )
        payload, elapsed_ms = await self._request_mtop(
            api=SEARCH_API,
            version=SEARCH_VERSION,
            data=data,
            spm_cnt="a21ybx.search.0.0",
            label="搜索",
        )
        return parse_search_response(
            payload,
            keyword=query.keyword,
            page=query.page,
            page_size=query.page_size,
            elapsed_ms=elapsed_ms,
        )

    async def get_item_detail(self, item_id: str) -> ItemDetail:
        """抓取单个商品的公开详情。"""

        data = build_detail_data(item_id)
        payload, _elapsed_ms = await self._request_mtop(
            api=DETAIL_API,
            version=DETAIL_VERSION,
            data=data,
            spm_cnt="a21ybx.item.0.0",
            label="商品详情",
        )
        try:
            return parse_item_detail(payload, item_id=item_id)
        except ValueError as exc:
            raise XianyuApiError(f"闲鱼商品详情返回格式异常：{exc}") from exc

    async def get_item_skus(self, item_id: str) -> ItemSkusResult:
        """只读获取多款式商品的款式、每个款式价格与库存。

        单款式商品由接口明确返回 ``FAIL_BIZ_ITEM_NOT_MULTI_SKU_ERROR``，
        这里转成 ``has_multi_sku=False`` 的正常结果，而不是错误。
        """

        data = build_sku_selector_data(item_id)
        try:
            payload, elapsed_ms = await self._request_mtop(
                api=SKU_SELECTOR_API,
                version=SKU_SELECTOR_VERSION,
                data=data,
                spm_cnt="a21ybx.item.0.0",
                label="款式选择",
            )
        except XianyuApiError as exc:
            if SKU_NOT_MULTI_MARKER in exc.message:
                return ItemSkusResult(
                    item_id=str(item_id),
                    has_multi_sku=False,
                    notes=[
                        "该商品未检测到多款式，页面标价对应唯一款式；实际优惠与成交价仍应以平台结算页为准。"
                    ],
                    fetched_at=datetime.now(timezone.utc),
                )
            raise
        try:
            return parse_sku_selector_response(
                payload,
                item_id=str(item_id),
                elapsed_ms=elapsed_ms,
            )
        except ValueError as exc:
            raise XianyuApiError(f"闲鱼款式选择返回格式异常：{exc}") from exc

    async def get_seller_reviews(
        self,
        seller_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
        review_filter: str = "all",
    ) -> SellerReviewsResult:
        """抓取卖家主页的公开评价列表（含不同角色，支持全部、好评、差评筛选）。"""

        data = build_rate_list_data(
            seller_id,
            page=page,
            page_size=page_size,
            review_filter=review_filter,
        )
        payload, elapsed_ms = await self._request_mtop(
            api=RATE_LIST_API,
            version=RATE_LIST_VERSION,
            data=data,
            spm_cnt="a21ybx.personal.0.0",
            label="卖家评价",
        )
        try:
            return parse_rate_list_response(
                payload,
                seller_id=str(seller_id),
                page=page,
                page_size=page_size,
                review_filter=review_filter,
                elapsed_ms=elapsed_ms,
            )
        except ValueError as exc:
            raise XianyuApiError(f"闲鱼卖家评价返回格式异常：{exc}") from exc

    async def _request_mtop(
        self,
        *,
        api: str,
        version: str,
        data: dict[str, Any],
        spm_cnt: str,
        label: str,
    ) -> tuple[dict[str, Any], int]:
        """调用 mtop 接口，统一处理签名、令牌刷新与错误映射。"""

        if not self.store.is_authenticated:
            raise NotLoggedInError("尚未登录闲鱼，请先在 GUI 中登录或导入有效 Cookie。")

        data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        url = f"https://h5api.m.goofish.com/h5/{api}/{version}/"

        async with self._lock:
            started = time.perf_counter()
            for attempt in range(2):
                await self._ensure_client()
                await self._respect_delay()
                assert self._client is not None

                token = self.store.token
                timestamp = str(int(time.time() * 1000))
                params = {
                    "jsv": H5_JSV,
                    "appKey": APP_KEY,
                    "t": timestamp,
                    "sign": make_sign(token, timestamp, data_json),
                    "api": api,
                    "v": version,
                    "type": "originaljson",
                    "dataType": "json",
                    "timeout": str(int(self.timeout * 1000)),
                    "accountSite": "xianyu",
                    "sessionOption": "AutoLoginOnly",
                    "spm_cnt": spm_cnt,
                }

                try:
                    response = await self._client.post(
                        url,
                        params=params,
                        data={"data": data_json},
                        headers={"Referer": "https://www.goofish.com/"},
                    )
                except httpx.TimeoutException as exc:
                    raise NetworkError("请求闲鱼接口超时，请检查网络后重试。") from exc
                except httpx.HTTPError as exc:
                    raise NetworkError(f"请求闲鱼接口失败：{type(exc).__name__}") from exc

                # 令牌可能随响应刷新，必须写回磁盘供下一次请求使用。
                self.store.merge_response_cookies(response.cookies)

                if response.status_code >= 400:
                    raise XianyuApiError(f"闲鱼接口返回 HTTP {response.status_code}，请稍后重试。")
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise XianyuApiError("闲鱼接口返回了非 JSON 内容，可能触发了安全校验。") from exc
                if not isinstance(payload, dict):
                    raise XianyuApiError("闲鱼接口返回格式异常。")

                rets = _ret_list(payload)
                ret_text = " ".join(rets)

                if _is_success(rets):
                    return payload, int((time.perf_counter() - started) * 1000)

                if any(code in ret_text for code in TOKEN_RETRY_CODES):
                    if attempt == 0:
                        # 响应里可能已经下发了新的 _m_h5_tk，重试时会重新加载 Cookie 再签名。
                        continue
                    raise SessionExpiredError("无法刷新闲鱼登录令牌，请重新登录。")

                if any(code in ret_text for code in RISK_CODES):
                    raise RiskControlError(_risk_message(label))

                if any(code in ret_text for code in SESSION_CODES) or (
                    "登录" in ret_text and "失效" in ret_text
                ):
                    raise SessionExpiredError("闲鱼登录态已失效，请重新登录。")

                if label == "商品详情" and any(
                    marker.upper() in ret_text.upper() for marker in ITEM_NOT_FOUND_MARKERS
                ):
                    raise ItemNotFoundError("商品不存在或已被删除。")

                raise XianyuApiError(f"闲鱼{label}接口返回错误：{ret_text or '未知错误'}")

        raise XianyuApiError(f"闲鱼{label}接口调用失败。")  # pragma: no cover - 正常不可达

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _ensure_client(self) -> None:
        if self._client is not None and self._client_revision == self.store.revision:
            return
        if self._client is not None:
            await self._client.aclose()

        jar = httpx.Cookies()
        for cookie in self.store.cookies:
            try:
                jar.set(
                    str(cookie["name"]),
                    str(cookie.get("value") or ""),
                    domain=str(cookie.get("domain") or ".goofish.com"),
                    path=str(cookie.get("path") or "/"),
                )
            except (KeyError, ValueError):
                continue

        self._client = httpx.AsyncClient(
            cookies=jar,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Cache-Control": "no-cache",
            },
            timeout=httpx.Timeout(self.timeout, connect=min(self.timeout, 10.0)),
            follow_redirects=True,
            verify=self.verify_ssl,
            transport=self.transport,
        )
        self._client_revision = self.store.revision

    async def _respect_delay(self) -> None:
        if self.delay > 0:
            elapsed = time.monotonic() - self._last_request_at
            remaining = self.delay - elapsed
            if remaining > 0:
                await asyncio.sleep(remaining)
        self._last_request_at = time.monotonic()


def _ret_list(payload: dict[str, Any]) -> list[str]:
    ret = payload.get("ret")
    if isinstance(ret, str):
        return [ret]
    if isinstance(ret, list):
        return [str(item) for item in ret]
    return []


def _risk_message(label: str) -> str:
    if label == "商品详情":
        return (
            "闲鱼商品详情接口返回安全校验（RGV587）。请回到 GUI 的详情弹层点击"
            "“在浏览器中验证”，程序会先尝试自动处理滑块，失败时由你手动完成；"
            "如果仍失败，可以重新登录或稍后再试。"
        )
    if label == "款式选择":
        return "闲鱼款式选择接口返回安全校验（RGV587）。请先暂停款式查询，稍后再试或重新登录；不要高频重试。"
    if label == "卖家评价":
        return (
            "闲鱼卖家评价接口返回安全校验（RGV587）。为避免继续触发风控，请先暂停评价查询，"
            "稍后再试或重新登录后再试。"
        )
    return (
        "闲鱼返回安全校验（RGV587）。请先在浏览器中手动登录闲鱼并完成页面提示的验证，然后回到本程序重新登录。"
    )


def _is_success(rets: list[str]) -> bool:
    if not rets:
        return False
    upper = [ret.upper() for ret in rets]
    return all("SUCCESS" in ret and "FAIL" not in ret for ret in upper)
