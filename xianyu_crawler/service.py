"""GUI 与 MCP 共用的业务服务层。"""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

from .client import XianyuClient
from .exceptions import (
    ImageFetchError,
    InvalidItemIdError,
    NotLoggedInError,
    RiskControlError,
    RiskCooldownError,
)
from .images import DownloadedImage, fetch_product_image
from .models import (
    Item,
    ItemDetail,
    ItemImagePayload,
    ItemSkusResult,
    SearchQuery,
    SearchResult,
    SellerReviewsResult,
)
from .parser import build_rate_list_data
from .session_store import SessionStore

DETAIL_CACHE_TTL_SECONDS = 60.0
DETAIL_CACHE_MAX_ITEMS = 100
DETAIL_RISK_COOLDOWN_SECONDS = 600.0
REVIEW_CACHE_TTL_SECONDS = 120.0
REVIEW_CACHE_MAX_ITEMS = 100
REVIEW_RISK_COOLDOWN_SECONDS = 600.0
SKU_CACHE_TTL_SECONDS = 60.0
SKU_CACHE_MAX_ITEMS = 100
SKU_RISK_COOLDOWN_SECONDS = 600.0
_ITEM_ID_PATTERN = re.compile(r"^\d{5,24}$")
_SELLER_ID_PATTERN = re.compile(r"^\d{5,24}$")
_ITEM_ID_HOSTS = ("goofish.com", "taobao.com", "tb.cn")

ImageLoader = Callable[[str], Awaitable[DownloadedImage]]


def normalize_item_id(value: str) -> str:
    """接受纯商品 ID 或闲鱼商品链接，返回数字商品 ID。"""

    text = str(value or "").strip()
    if not text:
        raise InvalidItemIdError("请输入商品 ID 或商品链接。")
    if _ITEM_ID_PATTERN.fullmatch(text):
        return text

    if "://" not in text:
        text = (
            f"https://{text.lstrip('/')}"
            if text.lower().startswith(("www.", "goofish.", "m."))
            else f"https://www.goofish.com/{text.lstrip('/')}"
        )
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    if host and any(host == suffix or host.endswith(f".{suffix}") for suffix in _ITEM_ID_HOSTS):
        query = parse_qs(parsed.query)
        for key in ("id", "itemId", "item_id"):
            for candidate in query.get(key, []):
                candidate = candidate.strip()
                if _ITEM_ID_PATTERN.fullmatch(candidate):
                    return candidate
        match = re.search(r"/(?:item|detail)/(\d{5,24})", parsed.path or "")
        if match:
            return match.group(1)

    raise InvalidItemIdError(
        "无法识别商品 ID 或链接。请输入数字商品 ID，或形如 https://www.goofish.com/item?id=123456789 的链接。"
    )


def _format_wait(seconds: float) -> str:
    total = max(1, int(seconds + 0.999))
    if total < 60:
        return f"{total} 秒"
    return f"{(total + 59) // 60} 分钟"


def normalize_seller_id(value: str) -> str:
    """卖家数字 ID（来自详情接口的 seller.id）。"""

    text = str(value or "").strip()
    if _SELLER_ID_PATTERN.fullmatch(text):
        return text
    raise InvalidItemIdError("卖家 ID 必须为 5 到 24 位数字。")


class XianyuService:
    """搜索与多页抓取。一个实例内部串行请求，避免并发触发风控。"""

    def __init__(
        self,
        store: SessionStore | None = None,
        client: XianyuClient | None = None,
        *,
        image_loader: ImageLoader | None = None,
    ) -> None:
        self.store = store or SessionStore()
        self.client = client or XianyuClient(self.store)
        self._image_loader = image_loader
        self.detail_cache_ttl = DETAIL_CACHE_TTL_SECONDS
        self.detail_risk_cooldown = DETAIL_RISK_COOLDOWN_SECONDS
        self._detail_cache: dict[str, tuple[float, ItemDetail]] = {}
        self._detail_risk_until = 0.0
        self.review_cache_ttl = REVIEW_CACHE_TTL_SECONDS
        self.review_risk_cooldown = REVIEW_RISK_COOLDOWN_SECONDS
        self._review_cache: dict[tuple[str, str, int, int], tuple[float, SellerReviewsResult]] = {}
        self._review_risk_until = 0.0
        self.sku_cache_ttl = SKU_CACHE_TTL_SECONDS
        self.sku_risk_cooldown = SKU_RISK_COOLDOWN_SECONDS
        self._sku_cache: dict[str, tuple[float, ItemSkusResult]] = {}
        self._sku_risk_until = 0.0

    async def search(self, query: SearchQuery) -> SearchResult:
        started = time.perf_counter()
        all_items: list[Item] = []
        seen: set[str] = set()
        total: int | None = None
        pages_fetched = 0
        has_more = False
        fetched_at = datetime.now(timezone.utc)

        for offset in range(query.pages):
            current = query.model_copy(
                update={"page": query.page + offset, "pages": 1},
            )
            page_result = await self.client.search_page(current)
            pages_fetched += 1
            total = page_result.total if page_result.total is not None else total
            has_more = page_result.has_more
            fetched_at = page_result.fetched_at

            new_count = 0
            for item in page_result.items:
                if item.id in seen:
                    continue
                seen.add(item.id)
                all_items.append(item)
                new_count += 1

            # 无结果、无下一页，或整页都是重复项时停止。
            if not page_result.items or not page_result.has_more or new_count == 0:
                break

        return SearchResult(
            keyword=query.keyword,
            page=query.page,
            page_size=query.page_size,
            pages_fetched=pages_fetched,
            total=total,
            has_more=has_more,
            items=all_items,
            fetched_at=fetched_at,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )

    async def get_detail(self, item_id: str) -> ItemDetail:
        """获取商品详情；成功结果在同一进程内短时缓存，减少重复请求。"""

        normalized = normalize_item_id(item_id)
        if not self.store.is_authenticated:
            raise NotLoggedInError("尚未登录闲鱼，请先在 GUI 中登录或导入有效 Cookie。")

        now = time.monotonic()
        cached = self._detail_cache.get(normalized)
        if cached is not None and now - cached[0] < self.detail_cache_ttl:
            return cached[1]
        if now < self._detail_risk_until:
            raise RiskCooldownError(self._cooldown_message(self._detail_risk_until - now))

        try:
            detail = await self.client.get_item_detail(normalized)
        except RiskControlError as exc:
            self._detail_risk_until = time.monotonic() + max(0.0, self.detail_risk_cooldown)
            raise RiskCooldownError(
                self._cooldown_message(self._detail_risk_until - time.monotonic())
            ) from exc

        self._detail_risk_until = 0.0
        self._remember_detail(detail)
        return detail

    def cache_detail(self, detail: ItemDetail) -> None:
        """放入一份已经获得的详情（例如来自浏览器验证窗口捕获的响应）。"""

        self._remember_detail(detail)

    def clear_detail_cooldown(self) -> None:
        """验证成功后允许立即重试一次详情请求。"""

        self._detail_risk_until = 0.0

    def _remember_detail(self, detail: ItemDetail) -> None:
        self._detail_cache[detail.id] = (time.monotonic(), detail)
        while len(self._detail_cache) > DETAIL_CACHE_MAX_ITEMS:
            self._detail_cache.pop(next(iter(self._detail_cache)))

    async def get_seller_reviews(
        self,
        seller_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
        review_filter: str = "all",
    ) -> SellerReviewsResult:
        """获取卖家公开评价；成功结果短时缓存，差评筛选通过 rateType=2 请求。"""

        normalized = normalize_seller_id(seller_id)
        # 提前校验参数，避免非法筛选条件进入缓存或触发网络请求。
        build_rate_list_data(
            normalized,
            page=page,
            page_size=page_size,
            review_filter=review_filter,
        )
        if not self.store.is_authenticated:
            raise NotLoggedInError("尚未登录闲鱼，请先在 GUI 中登录或导入有效 Cookie。")

        key = (normalized, review_filter, page, page_size)
        now = time.monotonic()
        cached = self._review_cache.get(key)
        if cached is not None and now - cached[0] < self.review_cache_ttl:
            return cached[1]
        if now < self._review_risk_until:
            raise RiskCooldownError(self._review_cooldown_message(self._review_risk_until - now))

        try:
            result = await self.client.get_seller_reviews(
                normalized,
                page=page,
                page_size=page_size,
                review_filter=review_filter,
            )
        except RiskControlError as exc:
            self._review_risk_until = time.monotonic() + max(0.0, self.review_risk_cooldown)
            raise RiskCooldownError(
                self._review_cooldown_message(self._review_risk_until - time.monotonic())
            ) from exc

        self._review_risk_until = 0.0
        self._review_cache[key] = (time.monotonic(), result)
        while len(self._review_cache) > REVIEW_CACHE_MAX_ITEMS:
            self._review_cache.pop(next(iter(self._review_cache)))
        return result

    async def get_item_skus(self, item_id: str) -> ItemSkusResult:
        """只读获取款式/SKU 价格与库存；成功结果短时缓存。"""

        normalized = normalize_item_id(item_id)
        if not self.store.is_authenticated:
            raise NotLoggedInError("尚未登录闲鱼，请先在 GUI 中登录或导入有效 Cookie。")

        now = time.monotonic()
        cached = self._sku_cache.get(normalized)
        if cached is not None and now - cached[0] < self.sku_cache_ttl:
            return cached[1]
        if now < self._sku_risk_until:
            raise RiskCooldownError(self._sku_cooldown_message(self._sku_risk_until - now))

        try:
            result = await self.client.get_item_skus(normalized)
        except RiskControlError as exc:
            self._sku_risk_until = time.monotonic() + max(0.0, self.sku_risk_cooldown)
            raise RiskCooldownError(
                self._sku_cooldown_message(self._sku_risk_until - time.monotonic())
            ) from exc

        self._sku_risk_until = 0.0
        self._sku_cache[normalized] = (time.monotonic(), result)
        while len(self._sku_cache) > SKU_CACHE_MAX_ITEMS:
            self._sku_cache.pop(next(iter(self._sku_cache)))
        return result

    async def get_item_image(self, item_id: str, index: int = 0) -> ItemImagePayload:
        """按需下载商品指定索引的一张图片；索引从 0 开始。"""

        detail = await self.get_detail(item_id)
        if not detail.images:
            raise ImageFetchError("该商品详情没有可查看的图片。")
        if not isinstance(index, int) or isinstance(index, bool):
            raise ValueError("index 必须为整数。")
        if index < 0 or index >= len(detail.images):
            raise ValueError(
                f"图片索引超出范围：该商品共有 {len(detail.images)} 张图片，"
                f"index 应为 0 到 {len(detail.images) - 1}。"
            )
        image = detail.images[index]
        downloaded = await self._load_image(image.url)
        return ItemImagePayload(
            item_id=detail.id,
            title=detail.title,
            index=index,
            image_count=len(detail.images),
            image_url=image.url,
            fetch_url=downloaded.fetch_url,
            mime_type=downloaded.mime_type,
            data=downloaded.data,
            resized=downloaded.resized,
        )

    async def _load_image(self, url: str) -> DownloadedImage:
        if self._image_loader is not None:
            return await self._image_loader(url)
        user_agent = getattr(self.client, "user_agent", None) or self.store.user_agent
        return await fetch_product_image(url, user_agent=user_agent)

    def _cooldown_message(self, seconds: float) -> str:
        wait = _format_wait(seconds)
        return (
            "详情接口刚刚触发了闲鱼的人机校验（RGV587）。为避免继续触发风控，"
            f"详情请求已暂停，请在约 {wait} 后重试；也可以在 GUI 的详情弹层中点击"
            "“在浏览器中验证”，程序会先尝试自动处理滑块，失败时由你手动完成，"
            "成功后自动重试。"
        )

    def _review_cooldown_message(self, seconds: float) -> str:
        wait = _format_wait(seconds)
        return (
            "卖家评价接口刚刚触发了闲鱼的人机校验（RGV587）。为避免继续触发风控，"
            f"评价请求已暂停，请在约 {wait} 后重试；冷却期内不要反复调用。"
        )

    def _sku_cooldown_message(self, seconds: float) -> str:
        wait = _format_wait(seconds)
        return (
            "款式选择接口刚刚触发了闲鱼的人机校验（RGV587）。为避免继续触发风控，"
            f"款式查询已暂停，请在约 {wait} 后重试；冷却期内不要反复调用。"
        )

    async def aclose(self) -> None:
        await self.client.aclose()
