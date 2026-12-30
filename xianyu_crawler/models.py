"""API JSON 模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SortKey = Literal["default", "newest", "price_asc", "price_desc", "reduce"]


class Item(BaseModel):
    """搜索结果中的一件商品。"""

    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    price: float | None = None
    price_text: str | None = None
    location: str | None = None
    image_url: str | None = None
    url: str
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list)


class SearchResult(BaseModel):
    """一次（或连续抓取多页后的）搜索结果。"""

    keyword: str
    page: int
    page_size: int
    pages_fetched: int = 1
    total: int | None = None
    has_more: bool = False
    items: list[Item] = Field(default_factory=list)
    fetched_at: datetime
    elapsed_ms: int = 0


class PriceSummary(BaseModel):
    """一组商品的价格统计；只统计单值正数价格。"""

    sample_size: int
    used: int
    missing: int
    non_positive: int
    currency: str = "CNY"
    min: float | None = None
    q1: float | None = None
    median: float | None = None
    q3: float | None = None
    max: float | None = None
    mean: float | None = None
    iqr: float | None = None
    lower_fence: float | None = None
    upper_fence: float | None = None
    below_ids: list[str] = Field(default_factory=list)
    above_ids: list[str] = Field(default_factory=list)


class GroupCount(BaseModel):
    """按地点或标签分组后的计数。"""

    name: str
    count: int


class SearchInsights(BaseModel):
    """基于一次搜索/抓取实际返回样本的统计，不代表平台整体。"""

    based_on: Literal["returned_items"] = "returned_items"
    sample_size: int
    truncated: bool = False
    price: PriceSummary
    locations: list[GroupCount] = Field(default_factory=list)
    locations_other: int = 0
    tags: list[GroupCount] = Field(default_factory=list)
    tags_other: int = 0
    notes: list[str] = Field(default_factory=list)


class ListingPriceInsight(BaseModel):
    current: float | None = None
    original: float | None = None
    saving: float | None = None
    saving_percent: float | None = None
    is_range: bool = False
    range_min: float | None = None
    range_max: float | None = None


class ItemInsights(BaseModel):
    """单件商品详情中的派生信息与数据缺口。"""

    listing_age_days: int | None = None
    created_at: datetime | None = None
    price: ListingPriceInsight
    description_chars: int
    image_count: int
    has_video: bool
    attribute_count: int
    tag_count: int
    missing_fields: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class UnrankedPrice(BaseModel):
    item_id: str
    reason: str


class PriceRankEntry(BaseModel):
    rank: int
    item_id: str
    title: str
    price: float


class PriceSpread(BaseModel):
    low_id: str
    high_id: str
    low: float
    high: float
    difference: float
    percent: float | None = None


class PriceComparison(BaseModel):
    currency: str = "CNY"
    ranking: list[PriceRankEntry] = Field(default_factory=list)
    unranked: list[UnrankedPrice] = Field(default_factory=list)
    spread: PriceSpread | None = None


class AttributeRow(BaseModel):
    name: str
    values: dict[str, str | None]


class AttributeComparison(BaseModel):
    rows: list[AttributeRow] = Field(default_factory=list)
    shared: list[str] = Field(default_factory=list)
    differing: list[str] = Field(default_factory=list)
    partial: list[str] = Field(default_factory=list)


class FieldComparison(BaseModel):
    field: str
    label: str
    values: dict[str, str | int | float | None]
    present_count: int
    all_equal: bool


class ComparisonResult(BaseModel):
    """多件商品的客观差异；不包含购买建议或真伪判断。"""

    price: PriceComparison
    attributes: AttributeComparison
    fields: list[FieldComparison] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


class SearchQuery(BaseModel):
    keyword: str = Field(min_length=1, max_length=80)
    page: int = Field(default=1, ge=1, le=50)
    pages: int = Field(default=1, ge=1, le=5)
    page_size: int = Field(default=30, ge=1, le=30)
    sort: SortKey = "default"
    min_price: float | None = Field(default=None, ge=0, le=100_000_000)
    max_price: float | None = Field(default=None, ge=0, le=100_000_000)

    @field_validator("keyword")
    @classmethod
    def _strip_keyword(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("关键词不能为空")
        return value

    @field_validator("max_price")
    @classmethod
    def _check_price_range(cls, value: float | None, info) -> float | None:
        minimum = info.data.get("min_price")
        if value is not None and minimum is not None and value < minimum:
            raise ValueError("最高价不能低于最低价")
        return value


class DetailImage(BaseModel):
    """商品详情中的一张图片。"""

    model_config = ConfigDict(extra="ignore")

    url: str
    is_main: bool = False
    width: int | None = None
    height: int | None = None
    type: int | None = None
    photo_search_url: str | None = None


class ItemAttribute(BaseModel):
    """商品参数/属性，例如成色、品牌、型号。"""

    model_config = ConfigDict(extra="ignore")

    name: str
    value: str
    property_id: str | None = None
    value_id: str | None = None


class DetailBadge(BaseModel):
    """卖家徽章/标签，保留文字、图标与链接。"""

    model_config = ConfigDict(extra="ignore")

    text: str | None = None
    image_url: str | None = None
    link: str | None = None


class SellerInfo(BaseModel):
    """商品详情页公开展示的卖家资料。"""

    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    nick: str | None = None
    avatar_url: str | None = None
    city: str | None = None
    publish_city: str | None = None
    signature: str | None = None
    summary: str | None = None
    registered_days: int | None = None
    sold_count: int | None = None
    item_count: int | None = None
    good_rate: str | None = None
    good_review_count: int | None = None
    default_review_count: int | None = None
    bad_review_count: int | None = None
    reply_rate: str | None = None
    reply_interval: str | None = None
    avg_reply_30d: float | None = None
    last_visit: str | None = None
    zhima_auth: bool | None = None
    zhima_level: str | None = None
    badges: list[DetailBadge] = Field(default_factory=list)
    credit_badge: DetailBadge | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ItemDetail(BaseModel):
    """商品详情。字段以公开页面能拿到的信息为准，额外字段放在 extra。"""

    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    url: str
    price: float | None = None
    price_text: str | None = None
    original_price: float | None = None
    min_price: float | None = None
    max_price: float | None = None
    price_unit: str | None = None
    price_note: str | None = None
    promotion_name: str | None = None
    promotion_desc: str | None = None
    promotion_tag: str | None = None
    promotion_price: float | None = None
    shipping: str | None = None
    quantity: int | None = None
    sold_count: int | None = None
    status: str | None = None
    status_text: str | None = None
    condition: str | None = None
    desc_tag: str | None = None
    location: str | None = None
    category_id: str | None = None
    description: str | None = None
    images: list[DetailImage] = Field(default_factory=list)
    video_url: str | None = None
    tags: list[str] = Field(default_factory=list)
    attributes: list[ItemAttribute] = Field(default_factory=list)
    browse_count: int | None = None
    want_count: int | None = None
    want_count_unit: str | None = None
    collect_count: int | None = None
    favor_count: int | None = None
    interact_favor_count: int | None = None
    appraisal_title: str | None = None
    appraisal_description: str | None = None
    appraisal_benefit: str | None = None
    created_at: datetime | None = None
    seller: SellerInfo = Field(default_factory=SellerInfo)
    extra: dict[str, Any] = Field(default_factory=dict)
    fetched_at: datetime


ReviewRating = Literal["positive", "negative", "unknown"]
ReviewRole = Literal["buyer", "seller"]
ReviewFilter = Literal["all", "positive", "negative"]


class ReviewDimension(BaseModel):
    """卖家评价中的一个细分维度。"""

    tag: str | None = None
    description: str | None = None


class ReviewAppend(BaseModel):
    """评价后的追评。"""

    label: str | None = None
    content: str | None = None
    images: list[str] = Field(default_factory=list)


class ReviewFollowUp(BaseModel):
    """评价下的补充内容（页面上的追加回复）。"""

    content: str | None = None
    created_at: str | None = None
    role: ReviewRole | None = None
    tags: list[str] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list)


class SellerReview(BaseModel):
    """卖家主页公开的单条评价；不包含评价人昵称、头像或 IP 等身份信息。"""

    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    rating: ReviewRating = "unknown"
    rate_code: int | None = None
    content: str | None = None
    created_at: str | None = None
    role: ReviewRole | None = None
    tags: list[str] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list)
    item_id: str | None = None
    dimensions: list[ReviewDimension] = Field(default_factory=list)
    append_reviews: list[ReviewAppend] = Field(default_factory=list)
    follow_up: ReviewFollowUp | None = None


class ReviewTab(BaseModel):
    """评价接口返回的可见页签（如全部、好评、有图）。"""

    name: str
    type: int | None = None
    count: int | None = None


class SellerReviewsResult(BaseModel):
    """卖家评价列表的一页结果，以及分页和可见页签信息。"""

    seller_id: str
    filter: ReviewFilter = "all"
    page: int
    page_size: int
    total: int | None = None
    returned: int = 0
    has_more: bool = False
    reviews: list[SellerReview] = Field(default_factory=list)
    tabs: list[ReviewTab] = Field(default_factory=list)
    fetched_at: datetime
    elapsed_ms: int = 0


class ItemImagePayload(BaseModel):
    """按需下载后的一张商品图片；MCP 层负责转成 ImageContent。"""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    item_id: str
    title: str | None = None
    index: int
    image_count: int
    image_url: str
    fetch_url: str
    mime_type: str
    data: bytes
    resized: bool = False


class SkuOption(BaseModel):
    """一个款式分组中的可选项。"""

    id: str | None = None
    value: str


class SkuSpecification(BaseModel):
    """页面的款式/SKU 分组，例如“款式”“颜色”“内存”。"""

    id: str | None = None
    name: str
    options: list[SkuOption] = Field(default_factory=list)


class SkuVariant(BaseModel):
    """一个具体款式组合及其价格、库存。"""

    model_config = ConfigDict(extra="ignore")

    sku_id: str | None = None
    options: dict[str, str] = Field(default_factory=dict)
    price: float | None = None
    price_text: str | None = None
    stock: int | None = None
    available: bool | None = None
    image_url: str | None = None
    promotion_label: str | None = None
    step_payment_price: float | None = None


class ItemSkusResult(BaseModel):
    """商品的款式、每个款式的价格与库存，以及价格口径提示。"""

    item_id: str
    has_multi_sku: bool = False
    variant_count: int = 0
    specifications: list[SkuSpecification] = Field(default_factory=list)
    variants: list[SkuVariant] = Field(default_factory=list)
    default_sku_id: str | None = None
    available_count: int | None = None
    out_of_stock_count: int | None = None
    unknown_stock_count: int | None = None
    quantity_adjust: bool | None = None
    notes: list[str] = Field(default_factory=list)
    fetched_at: datetime
    elapsed_ms: int = 0


class SessionStatus(BaseModel):
    """展示给 GUI / MCP 的会话状态；不包含完整凭据。"""

    authenticated: bool
    has_cookies: bool
    has_token: bool
    user_id: str | None = None
    token_masked: str | None = None
    updated_at: datetime | None = None
    source: str | None = None


LoginState = Literal["idle", "launching", "waiting", "success", "error", "cancelled"]


class LoginStatus(BaseModel):
    state: LoginState = "idle"
    message: str = ""
    browser_open: bool = False


VerifyState = Literal["idle", "launching", "waiting", "success", "error", "cancelled"]
AutoVerifyState = Literal[
    "disabled",
    "watching",
    "solving",
    "solved",
    "failed",
    "unsupported",
]


class VerifyStatus(BaseModel):
    """浏览器人机验证流程的状态。"""

    state: VerifyState = "idle"
    message: str = ""
    browser_open: bool = False
    item_id: str | None = None
    auto_verify: bool = False
    auto_state: AutoVerifyState = "disabled"
    attempts: int = 0


class LoginStartResponse(BaseModel):
    status: LoginStatus


class ImportCookieRequest(BaseModel):
    text: str = Field(
        min_length=1,
        description="Cookie 字符串、Cookie 对象 JSON 或浏览器存储状态 JSON",
    )
