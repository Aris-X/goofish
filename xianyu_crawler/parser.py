"""mtop 搜索请求构造与响应解析。

请求格式参考闲鱼 PC 站前端当前使用的 ``mtop.taobao.idlemtopsearch.pc.search``。
解析时对字段做了容错，接口小改时不会因为单个标签或价格格式导致整页失败。
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from typing import Any, Iterable

from .models import (
    DetailBadge,
    DetailImage,
    Item,
    ItemAttribute,
    ItemDetail,
    ItemSkusResult,
    ReviewAppend,
    ReviewDimension,
    ReviewFollowUp,
    ReviewTab,
    SearchResult,
    SellerInfo,
    SellerReview,
    SellerReviewsResult,
    SkuOption,
    SkuSpecification,
    SkuVariant,
)

SEARCH_API = "mtop.taobao.idlemtopsearch.pc.search"
SEARCH_VERSION = "1.0"
DETAIL_API = "mtop.taobao.idle.pc.detail"
DETAIL_VERSION = "1.0"
RATE_LIST_API = "mtop.idle.web.trade.rate.list"
RATE_LIST_VERSION = "1.0"
SKU_SELECTOR_API = "mtop.taobao.idle.trade.common.sku.selector"
SKU_SELECTOR_VERSION = "1.0"
SKU_NOT_MULTI_MARKER = "FAIL_BIZ_ITEM_NOT_MULTI_SKU_ERROR"
APP_KEY = "34839810"
H5_JSV = "2.7.2"
ITEM_URL = "https://www.goofish.com/item?id={item_id}"

# 与页面筛选器的取值保持一致。
SORT_KEYS = ("default", "newest", "price_asc", "price_desc", "reduce")
REVIEW_FILTER_TO_RATE_TYPE = {"all": 0, "positive": 1, "negative": 2}

_TAG_TEXT_KEYS = ("text", "tagText", "textContent", "name", "label", "title")


def build_search_data(
    keyword: str,
    page: int = 1,
    page_size: int = 30,
    sort: str = "default",
    min_price: float | int | None = None,
    max_price: float | int | None = None,
) -> dict[str, Any]:
    """构造 mtop 的 ``data`` 对象（随后由客户端 JSON 序列化并签名）。"""

    if sort not in SORT_KEYS:
        raise ValueError(f"不支持的排序方式：{sort}")
    if page < 1:
        raise ValueError("page 必须大于等于 1")
    if not 1 <= page_size <= 30:
        raise ValueError("page_size 必须在 1 到 30 之间")

    data: dict[str, Any] = {
        "pageNumber": page,
        "keyword": keyword,
        "fromFilter": False,
        "rowsPerPage": page_size,
        "sortValue": "",
        "sortField": "",
        "customDistance": "",
        "gps": "",
        "propValueStr": {},
        "customGps": "",
        "searchReqFromPage": "pcSearch",
        "extraFilterValue": "{}",
        "userPositionJson": "{}",
    }

    filters: list[str] = []
    if sort == "newest":
        filters.append("publishDays:3;")
        data["fromFilter"] = True
    elif sort in {"price_asc", "price_desc"}:
        data["sortField"] = "price"
        data["sortValue"] = "asc" if sort == "price_asc" else "desc"
        data["fromFilter"] = True
    elif sort == "reduce":
        data["sortField"] = "reduce"
        data["sortValue"] = "desc"
        data["fromFilter"] = True

    if min_price is not None or max_price is not None:
        low = "" if min_price is None else _compact_number(min_price)
        high = "" if max_price is None else _compact_number(max_price)
        filters.append(f"priceRange:{low},{high};")
        data["fromFilter"] = True

    if filters:
        data["propValueStr"] = {"searchFilter": "".join(filters)}

    return data


def _compact_number(value: float | int) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number)


def build_detail_data(item_id: str) -> dict[str, Any]:
    """构造商品详情请求的 ``data`` 对象。"""

    item_id = str(item_id).strip()
    if not item_id.isdigit():
        raise ValueError("商品 ID 必须为数字")
    return {"itemId": item_id}


def build_sku_selector_data(item_id: str) -> dict[str, Any]:
    """构造只读款式/SKU 选择器请求的 ``data`` 对象。"""

    item_id = str(item_id).strip()
    if not item_id.isdigit():
        raise ValueError("商品 ID 必须为数字")
    return {"itemId": item_id}


def build_rate_list_data(
    seller_id: str,
    *,
    page: int = 1,
    page_size: int = 20,
    review_filter: str = "all",
) -> dict[str, Any]:
    """构造卖家评价列表请求的 ``data`` 对象。

    ``rateType`` 的页面取值：0=全部，1=好评，2=差评/非好评。
    网页的“有图”“来自买家”等页签使用其他值，不作为本工具的固定筛选。
    """

    seller = str(seller_id).strip()
    if not re.fullmatch(r"\d{5,24}", seller):
        raise ValueError("卖家 ID 必须为 5 到 24 位数字")
    if review_filter not in REVIEW_FILTER_TO_RATE_TYPE:
        raise ValueError("评价筛选仅支持 all、positive 或 negative")
    try:
        page_number = int(page)
        rows_per_page = int(page_size)
    except (TypeError, ValueError) as exc:
        raise ValueError("page 与 page_size 必须为整数") from exc
    if not 1 <= page_number <= 100:
        raise ValueError("page 必须在 1 到 100 之间")
    if not 1 <= rows_per_page <= 20:
        raise ValueError("page_size 必须在 1 到 20 之间")

    return {
        "rateType": REVIEW_FILTER_TO_RATE_TYPE[review_filter],
        "ratedUid": seller,
        "raterType": 0,
        "rowsPerPage": rows_per_page,
        "pageNumber": page_number,
        "foldFlag": 0,
        "fishAdCode": "330110",
        "extraTag": "",
    }


def parse_search_response(
    payload: dict[str, Any],
    *,
    keyword: str,
    page: int,
    page_size: int,
    pages_fetched: int = 1,
    elapsed_ms: int = 0,
    fetched_at: datetime | None = None,
) -> SearchResult:
    """把 mtop 响应转换为稳定的 :class:`SearchResult`。"""

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        data = {}

    raw_items = data.get("resultList")
    if not isinstance(raw_items, list):
        raw_items = []

    items: list[Item] = []
    seen: set[str] = set()
    for entry in raw_items:
        item = parse_search_item(entry)
        if item is None or item.id in seen:
            continue
        seen.add(item.id)
        items.append(item)

    total = _find_total(data)
    if total is None:
        has_more = len(items) >= page_size
    else:
        has_more = page * page_size < total

    return SearchResult(
        keyword=keyword,
        page=page,
        page_size=page_size,
        pages_fetched=pages_fetched,
        total=total,
        has_more=has_more,
        items=items,
        fetched_at=fetched_at or datetime.now(timezone.utc),
        elapsed_ms=elapsed_ms,
    )


def parse_search_item(entry: Any) -> Item | None:
    """解析列表中的单张卡片。无法识别时返回 ``None``（例如广告位）。"""

    if not isinstance(entry, dict):
        return None
    data = entry.get("data")
    if not isinstance(data, dict):
        data = entry
    item_container = data.get("item")
    if not isinstance(item_container, dict):
        return None
    main = item_container.get("main")
    if not isinstance(main, dict):
        return None
    content = main.get("exContent")
    if not isinstance(content, dict):
        return None

    click_param = main.get("clickParam")
    args = click_param.get("args") if isinstance(click_param, dict) else {}
    if not isinstance(args, dict):
        args = {}

    item_id = _to_str(content.get("itemId") or content.get("id") or args.get("id") or args.get("itemId"))
    title = _clean_text(content.get("title") or content.get("titleText") or "")
    if not item_id or not title:
        return None

    price = _parse_price(content.get("price"))
    if price is None:
        price = _parse_price(content.get("priceText"))
    price_text = _clean_text(content.get("priceText") or "") or None
    if price_text is None and price is not None:
        price_text = f"¥{_compact_number(price)}"

    image_url = _normalize_url(_to_str(content.get("picUrl") or content.get("mainPicUrl")))
    location = _clean_text(content.get("area") or content.get("city") or "") or None
    category_id = _to_str(args.get("cCatId") or content.get("categoryId")) or None
    tags = _extract_tags(content.get("fishTags"))

    return Item(
        id=item_id,
        title=title,
        price=price,
        price_text=price_text,
        location=location,
        image_url=image_url,
        url=ITEM_URL.format(item_id=item_id),
        category_id=category_id,
        tags=tags,
    )


# ---------------------------------------------------------------------------
# 商品详情
# ---------------------------------------------------------------------------

# 这些字段已经转换成结构化的顶层字段，不再重复放进 extra。
_ITEM_MAPPED_KEYS = frozenset(
    {
        "itemId",
        "title",
        "soldPrice",
        "originalPrice",
        "minPrice",
        "maxPrice",
        "priceUnit",
        "defaultPriceDesc",
        "desc",
        "imageInfos",
        "itemStatusStr",
        "itemStatus",
        "transportFee",
        "quantity",
        "soldCnt",
        "browseCnt",
        "wantCnt",
        "collectCnt",
        "favorCnt",
        "interactFavorCnt",
        "gmtCreate",
        "categoryId",
        "descTag",
        "cpvLabels",
    }
)
_ITEM_EXCLUDED_KEYS = frozenset(
    {
        "trackParams",
        "reportUrl",
        "shareData",
        "createOrderUrl",
        "channelUmpCreateOrderUrl",
        "liveRoomCreateOrderUrl",
        "croControl",
    }
)
_SELLER_MAPPED_KEYS = frozenset(
    {
        "sellerId",
        "nick",
        "portraitUrl",
        "city",
        "publishCity",
        "signature",
        "xianyuSummary",
        "userRegDay",
        "hasSoldNumInteger",
        "itemCount",
        "newGoodRatioRate",
        "replyRatio24h",
        "replyInterval",
        "avgReply30dLong",
        "lastVisitTime",
        "zhimaAuth",
        "zhimaLevelInfo",
        "remarkDO",
    }
)
_RESPONSE_EXCLUDED_KEYS = frozenset(
    {
        "itemDO",
        "sellerDO",
        "buyerDO",
        "b2cBuyerDO",
        "trackParams",
        "configInfo",
        "uiTemplateDO",
        "b2cUiIdleDetailConfigDO",
        "uiCountDownInfoDO",
    }
)

# 联系方式与内部跟踪字段不作为公开信息返回。
_PRIVATE_KEY_TOKENS = (
    "phone",
    "mobile",
    "email",
    "wechat",
    "weixin",
    "wxid",
    "contact",
    "address",
    "idcard",
    "identitycard",
    "realname",
    "bankcard",
    "bankaccount",
    "alipayaccount",
)
_PRIVATE_EXACT_KEYS = frozenset({"qq", "tel", "wechatid"})


def parse_item_detail(
    payload: dict[str, Any],
    *,
    item_id: str,
    fetched_at: datetime | None = None,
) -> ItemDetail:
    """把 ``mtop.taobao.idle.pc.detail`` 的响应解析为 :class:`ItemDetail`。

    页面显示的字段做结构化映射；其余公开展示字段保留在 ``extra`` 中，
    同时过滤买家数据、跟踪参数和联系方式类字段。
    """

    if not isinstance(payload, dict):
        raise ValueError("详情响应格式异常")
    raw_data = payload.get("data")
    if not isinstance(raw_data, dict):
        raise ValueError("详情响应缺少 data")

    nested = raw_data.get("itemDetailDO")
    if isinstance(nested, dict):
        detail = nested
        response_source = {key: value for key, value in raw_data.items() if key != "itemDetailDO"}
    else:
        detail = raw_data
        response_source = raw_data

    item = detail.get("itemDO")
    if not isinstance(item, dict) or not item:
        raise ValueError("详情响应缺少 itemDO")
    seller_raw = detail.get("sellerDO")
    seller_raw = seller_raw if isinstance(seller_raw, dict) else {}
    track_raw = detail.get("trackParams")
    track = track_raw if isinstance(track_raw, dict) else {}

    canonical_id = _to_str(item_id) or _to_str(item.get("itemId")) or _to_str(track.get("itemId"))
    if not canonical_id:
        raise ValueError("无法识别商品 ID")

    title = _clean_text(item.get("title") or item.get("titleText") or "") or "未命名商品"

    desc_tag = _clean_text(item.get("descTag") or "") or None
    description = _clean_multiline(item.get("desc") or "")
    if not description:
        description = _rich_text_to_plain(item.get("richTextDesc"))

    attributes: list[ItemAttribute] = []
    for entry in item.get("cpvLabels") or []:
        if not isinstance(entry, dict):
            continue
        name = _clean_text(entry.get("propertyName") or "")
        value = _clean_text(entry.get("valueName") or "")
        if not name or not value:
            continue
        attributes.append(
            ItemAttribute(
                name=name,
                value=value,
                property_id=_to_str(entry.get("propertyId")) or None,
                value_id=_to_str(entry.get("valueId")) or None,
            )
        )

    condition = _find_condition(attributes, desc_tag)
    tags = _collect_detail_tags(item, desc_tag)
    images = _parse_detail_images(item.get("imageInfos"))
    video_url = _extract_video_url(item.get("videoPlayInfo"))
    price_info = _parse_detail_price(item)

    category_id = _to_str(item.get("categoryId"))
    if not category_id:
        item_cat = item.get("itemCatDTO")
        if isinstance(item_cat, dict):
            category_id = _to_str(item_cat.get("catId"))
    if not category_id:
        category_id = _to_str(track.get("categoryId"))

    location = _first_text(
        item.get("location"),
        item.get("area"),
        seller_raw.get("publishCity"),
        seller_raw.get("city"),
    )

    status = _clean_text(item.get("itemStatusStr") or "") or None
    status_code = _to_int(item.get("itemStatus"))

    appraisal = item.get("appraiseInfo")
    appraisal = appraisal if isinstance(appraisal, dict) else {}
    appraisal_title = _clean_text(appraisal.get("serviceDetailTitle") or appraisal.get("title") or "") or None
    appraisal_description = (
        _clean_text(appraisal.get("serviceDescription") or appraisal.get("description") or "") or None
    )
    appraisal_benefit = (
        _clean_text(appraisal.get("yhbServiceBenefitDesc") or appraisal.get("serviceBenefitDesc") or "")
        or None
    )

    item_extra = _make_public_extra(
        item,
        _ITEM_MAPPED_KEYS | _ITEM_EXCLUDED_KEYS,
    )
    seller_extra = _make_public_extra(seller_raw, _SELLER_MAPPED_KEYS)
    seller = _parse_seller(seller_raw, seller_extra)
    response_extra = _make_public_extra(
        response_source if isinstance(response_source, dict) else {},
        _RESPONSE_EXCLUDED_KEYS,
    )

    return ItemDetail(
        id=canonical_id,
        title=title,
        url=ITEM_URL.format(item_id=canonical_id),
        price=price_info["price"],
        price_text=price_info["price_text"],
        original_price=price_info["original_price"],
        min_price=price_info["min_price"],
        max_price=price_info["max_price"],
        price_unit=price_info["price_unit"],
        price_note=price_info["price_note"],
        promotion_name=price_info["promotion_name"],
        promotion_desc=price_info["promotion_desc"],
        promotion_tag=price_info["promotion_tag"],
        promotion_price=price_info["promotion_price"],
        shipping=_clean_text(item.get("transportFee") or "") or None,
        quantity=_to_int(item.get("quantity")),
        sold_count=_to_int(item.get("soldCnt")),
        status=status,
        status_text=_status_text(status, status_code),
        condition=condition,
        desc_tag=desc_tag,
        location=location,
        category_id=category_id or None,
        description=description or None,
        images=images,
        video_url=video_url,
        tags=tags,
        attributes=attributes,
        browse_count=_to_int(item.get("browseCnt")),
        want_count=_to_int(item.get("wantCnt")),
        want_count_unit=_clean_text(item.get("wantCntUnit") or "") or None,
        collect_count=_to_int(item.get("collectCnt")),
        favor_count=_to_int(item.get("favorCnt")),
        interact_favor_count=_to_int(item.get("interactFavorCnt")),
        appraisal_title=appraisal_title,
        appraisal_description=appraisal_description,
        appraisal_benefit=appraisal_benefit,
        created_at=_parse_timestamp(item.get("gmtCreate")),
        seller=seller,
        extra={
            "item": item_extra,
            "seller": seller_extra,
            "response": response_extra,
        },
        fetched_at=fetched_at or datetime.now(timezone.utc),
    )


def _parse_detail_price(item: dict[str, Any]) -> dict[str, Any]:
    sold_raw = _to_str(item.get("soldPrice"))
    sold_price = _parse_price(item.get("soldPrice"))
    original_price = _parse_price(item.get("originalPrice"))
    if original_price is not None and original_price <= 0:
        original_price = None
    min_price = _parse_price(item.get("minPrice"))
    max_price = _parse_price(item.get("maxPrice"))
    if min_price is not None and min_price <= 0:
        min_price = None
    if max_price is not None and max_price <= 0:
        max_price = None

    default_desc = _clean_text(item.get("defaultPriceDesc") or "")
    price_unit = _clean_text(item.get("priceUnit") or "")

    promo_raw = item.get("promotionPriceDO")
    promo = promo_raw if isinstance(promo_raw, dict) else {}
    promo_min = _parse_price(promo.get("promotionPriceMin"))
    if promo_min is None:
        promo_min = _parse_price(promo.get("promotionPrice"))
    promo_name = _clean_text(promo.get("promotionName") or "")
    promo_desc = _clean_text(promo.get("promotionDesc") or "")
    promo_tag = _clean_text(promo.get("promotionPriceTag") or "")

    price = sold_price
    price_text: str | None = None
    numeric_text = False
    if min_price is not None and max_price is not None and max_price >= min_price:
        price = min_price
        price_text = f"¥{_compact_number(min_price)} - {_compact_number(max_price)}"
        numeric_text = True
    elif default_desc:
        price_text = default_desc
    elif sold_raw == "0":
        price = 0.0
        price_text = "免费送"
    elif promo_min is not None:
        price = promo_min
        price_text = f"¥{_compact_number(promo_min)}"
        numeric_text = True
    elif sold_price is not None:
        price_text = f"¥{_compact_number(sold_price)}"
        numeric_text = True
    if numeric_text and price_text and price_unit:
        price_text = f"{price_text}{price_unit}"

    return {
        "price": price,
        "price_text": price_text,
        "original_price": original_price,
        "min_price": min_price,
        "max_price": max_price,
        "price_unit": price_unit or None,
        "price_note": default_desc or None,
        "promotion_name": promo_name or None,
        "promotion_desc": promo_desc or None,
        "promotion_tag": promo_tag or None,
        "promotion_price": promo_min,
    }


def _parse_detail_images(raw: Any) -> list[DetailImage]:
    images: list[DetailImage] = []
    seen: set[str] = set()
    entries = raw if isinstance(raw, list) else []
    for entry in entries:
        if isinstance(entry, str):
            meta: dict[str, Any] = {}
            url = _normalize_url(entry)
        elif isinstance(entry, dict):
            meta = entry
            url = _normalize_url(_to_str(entry.get("url") or entry.get("src") or entry.get("imageUrl") or ""))
        else:
            continue
        if not url or url in seen:
            continue
        seen.add(url)
        images.append(
            DetailImage(
                url=url,
                is_main=bool(meta.get("major") or meta.get("isMain")),
                width=_to_int(meta.get("widthSize") or meta.get("width")),
                height=_to_int(meta.get("heightSize") or meta.get("height")),
                type=_to_int(meta.get("type")),
                photo_search_url=_normalize_url(_to_str(meta.get("photoSearchUrl") or "")) or None,
            )
        )
    return images


def _extract_video_url(raw: Any) -> str | None:
    if isinstance(raw, dict):
        for key in ("url", "playUrl", "videoUrl", "src"):
            url = _normalize_url(_to_str(raw.get(key) or ""))
            if url:
                return url
        return None
    return _normalize_url(_to_str(raw or "")) or None


def parse_rate_list_response(
    payload: dict[str, Any],
    *,
    seller_id: str,
    page: int,
    page_size: int,
    review_filter: str = "all",
    elapsed_ms: int = 0,
    fetched_at: datetime | None = None,
) -> SellerReviewsResult:
    """把卖家评价列表响应解析为稳定的模型。"""

    if not isinstance(payload, dict):
        raise ValueError("评价响应格式异常")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("评价响应缺少 data")

    raw_cards = data.get("cardList")
    entries = raw_cards if isinstance(raw_cards, list) else []
    reviews: list[SellerReview] = []
    seen: set[str] = set()
    for entry in entries:
        review = parse_seller_review(entry)
        if review is None:
            continue
        if review_filter == "negative" and review.rating == "positive":
            continue
        if review_filter == "positive" and review.rating != "positive":
            continue
        if review.id:
            if review.id in seen:
                continue
            seen.add(review.id)
        reviews.append(review)

    raw_tabs = data.get("rateTabDOList")
    tab_entries = raw_tabs if isinstance(raw_tabs, list) else []
    tabs: list[ReviewTab] = []
    seen_tabs: set[tuple[str, int | None]] = set()
    for entry in tab_entries:
        if not isinstance(entry, dict):
            continue
        name = _clean_text(entry.get("tabName") or "")
        if not name:
            continue
        tab_type = _to_int(entry.get("tabType"))
        marker = (name, tab_type)
        if marker in seen_tabs:
            continue
        seen_tabs.add(marker)
        tabs.append(
            ReviewTab(
                name=name,
                type=tab_type,
                count=_to_int(entry.get("tabCount")),
            )
        )

    return SellerReviewsResult(
        seller_id=str(seller_id),
        filter=review_filter,  # type: ignore[arg-type]
        page=page,
        page_size=page_size,
        total=_to_int(data.get("totalCount")),
        returned=len(reviews),
        has_more=_to_bool(data.get("nextPage")),
        reviews=reviews,
        tabs=tabs,
        fetched_at=fetched_at or datetime.now(timezone.utc),
        elapsed_ms=elapsed_ms,
    )


def parse_seller_review(entry: Any) -> SellerReview | None:
    """解析一张评价卡片；只保留公开评价内容，不返回评价人身份字段。"""

    if not isinstance(entry, dict):
        return None
    card_type = _to_int(entry.get("cardType"))
    if card_type is not None and card_type != 1040:
        return None

    data = entry.get("cardData")
    if not isinstance(data, dict):
        data = entry
    if not data:
        return None

    rate_code = _to_int(data.get("rate"))
    rating = _review_rating(rate_code)
    tags = _parse_rate_tags(data.get("rateTagList"))
    content = _clean_multiline(data.get("feedback") or "") or None
    images = _normalize_url_list(data.get("pictCdnUrlList") or data.get("picUrls"))
    created_at = _clean_text(data.get("gmtCreate") or data.get("gmtCreateStr") or "") or None
    dimensions = _parse_review_dimensions(data.get("dimensionContext"))
    append_reviews = _parse_review_appends(data.get("appendRateList"))
    follow_up = _parse_review_follow_up(data.get("hostAppendRate"))
    item_number = _to_int(data.get("itemId"))
    review_id = _to_str(data.get("rateId")) or None

    if not any(
        (
            review_id,
            content,
            images,
            append_reviews,
            follow_up,
            dimensions,
            rate_code is not None,
        )
    ):
        return None

    return SellerReview(
        id=review_id,
        rating=rating,
        rate_code=rate_code,
        content=content,
        created_at=created_at,
        role=_review_role(tags),
        tags=tags,
        images=images,
        item_id=str(item_number) if item_number is not None and item_number > 0 else None,
        dimensions=dimensions,
        append_reviews=append_reviews,
        follow_up=follow_up,
    )


def parse_sku_selector_response(
    payload: dict[str, Any],
    *,
    item_id: str,
    elapsed_ms: int = 0,
    fetched_at: datetime | None = None,
) -> ItemSkusResult:
    """把只读款式选择器响应解析为款式、价格与库存。

    接口只在商品配置了多款式时成功；单款式由客户端根据明确的业务错误
    ``FAIL_BIZ_ITEM_NOT_MULTI_SKU_ERROR`` 处理。这里缺少可解析的款式数据时
    会报错，避免把解析失败误当成“单款式”。
    """

    if not isinstance(payload, dict):
        raise ValueError("款式响应格式异常")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("款式响应缺少 data")

    raw_components = data.get("components")
    components = raw_components if isinstance(raw_components, list) else []
    raw_specs = _component_data(components, "specificationInfo", data, "specificationInfo")
    specifications = _parse_sku_specifications(raw_specs)
    sku_info = data.get("skuInfo")
    variants = _parse_sku_variants(sku_info, specifications)
    if not specifications and not variants:
        raise ValueError("款式响应缺少款式信息")

    raw_quantity = _component_data(
        components,
        "quantityInfo",
        data,
        "quantityInfo",
        "skuQuantityInfo",
    )
    quantity = raw_quantity if isinstance(raw_quantity, dict) else {}
    quantity_adjust = _optional_bool(quantity.get("quantityAdjust"))

    available_count = sum(1 for variant in variants if variant.available is True) if variants else None
    out_of_stock_count = sum(1 for variant in variants if variant.available is False) if variants else None
    unknown_stock_count = sum(1 for variant in variants if variant.available is None) if variants else None
    default_sku_id = next(
        (variant.sku_id for variant in variants if variant.available is True),
        None,
    )

    notes = _sku_notes(
        variants,
        available_count=available_count,
        out_of_stock_count=out_of_stock_count,
        unknown_stock_count=unknown_stock_count,
        quantity_adjust=quantity_adjust,
    )
    return ItemSkusResult(
        item_id=str(item_id),
        has_multi_sku=True,
        variant_count=len(variants),
        specifications=specifications,
        variants=variants,
        default_sku_id=default_sku_id,
        available_count=available_count,
        out_of_stock_count=out_of_stock_count,
        unknown_stock_count=unknown_stock_count,
        quantity_adjust=quantity_adjust,
        notes=notes,
        fetched_at=fetched_at or datetime.now(timezone.utc),
        elapsed_ms=elapsed_ms,
    )


def _component_data(
    components: list[Any],
    render: str,
    data: dict[str, Any],
    *fallback_keys: str,
) -> Any:
    for component in components:
        if not isinstance(component, dict) or component.get("render") != render:
            continue
        value = component.get("data")
        if isinstance(value, (dict, list)):
            return value
    for key in fallback_keys:
        if key in data:
            return data[key]
    return None


def _parse_sku_specifications(raw: Any) -> list[SkuSpecification]:
    entries = raw if isinstance(raw, list) else []
    specifications: list[SkuSpecification] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        name = _clean_text(entry.get("specificationName") or entry.get("name") or "")
        if not name:
            name = f"规格{index + 1}"
        spec_id = _to_str(entry.get("specificationId") or entry.get("id")) or None
        raw_options = entry.get("specificationList")
        option_entries = raw_options if isinstance(raw_options, list) else []
        options: list[SkuOption] = []
        for option in option_entries:
            if not isinstance(option, dict):
                continue
            value = _clean_text(option.get("value") or option.get("name") or option.get("text") or "")
            if not value:
                continue
            option_id = _to_str(option.get("id") or option.get("optionId") or option.get("valueId")) or None
            options.append(SkuOption(id=option_id, value=value))
        if options:
            specifications.append(SkuSpecification(id=spec_id, name=name, options=options))
    return specifications


def _parse_sku_variants(raw: Any, specifications: list[SkuSpecification]) -> list[SkuVariant]:
    entries: list[tuple[str, Any]] = []
    if isinstance(raw, dict):
        entries = [(str(key), value) for key, value in raw.items()]
    elif isinstance(raw, list):
        for index, value in enumerate(raw):
            if isinstance(value, dict):
                key = _to_str(value.get("key") or value.get("id")) or str(index)
                entries.append((key, value))

    value_maps: list[dict[str, str]] = []
    rank_maps: list[dict[str, int]] = []
    for specification in specifications:
        value_maps.append({option.id: option.value for option in specification.options if option.id})
        rank_maps.append(
            {option.id: index for index, option in enumerate(specification.options) if option.id}
        )

    ranked: list[tuple[tuple[int, ...], int, SkuVariant]] = []
    for position, (key, value) in enumerate(entries):
        if not isinstance(value, dict):
            continue
        parts = key.split("#") if key else []
        options: dict[str, str] = {}
        ranks: list[int] = []
        for index, part in enumerate(parts):
            if index >= len(specifications):
                break
            name = specifications[index].name
            options[name] = value_maps[index].get(part, part)
            ranks.append(rank_maps[index].get(part, len(rank_maps[index])))

        price = _parse_price(value.get("skuPrice"))
        if price is None:
            price = _parse_price(value.get("price"))
        stock = _to_int(value.get("quantity"))
        if stock is None:
            stock = _to_int(value.get("stock"))
        image_url = _normalize_url(
            _to_str(value.get("skuPicUrl") or value.get("picUrl") or value.get("imageUrl"))
        )
        variant = SkuVariant(
            sku_id=_to_str(value.get("skuId") or value.get("id")) or None,
            options=options,
            price=price,
            price_text=f"¥{_compact_number(price)}" if price is not None else None,
            stock=stock,
            available=stock > 0 if stock is not None else None,
            image_url=image_url or None,
            promotion_label=_clean_text(value.get("promotionPriceName") or "") or None,
            step_payment_price=_parse_price(value.get("stepPaymentPrice")),
        )
        ranked.append((tuple(ranks), position, variant))

    ranked.sort(key=lambda entry: (entry[0], entry[1]))
    return [variant for _, _, variant in ranked]


def _sku_notes(
    variants: list[SkuVariant],
    *,
    available_count: int | None,
    out_of_stock_count: int | None,
    unknown_stock_count: int | None,
    quantity_adjust: bool | None,
) -> list[str]:
    notes = [
        "该商品有多个款式；页面标题、主图和标价可能只对应其中某一款，"
        "不能仅凭标题判断该价格对应哪一种具体物品。"
    ]
    if not variants:
        notes.append("接口返回了款式分组，但未返回具体款式的价格/库存，请以购买页为准。")
    else:
        prices = sorted({variant.price for variant in variants if variant.price is not None})
        if len(prices) > 1:
            notes.append(
                f"不同款式价格不同（¥{_compact_number(prices[0])} 至 "
                f"¥{_compact_number(prices[-1])}），请按具体款式核对价格。"
            )
        if out_of_stock_count:
            notes.append(f"有 {out_of_stock_count} 个款式库存为 0，可能无法购买。")
        if available_count is not None and available_count == 0 and not out_of_stock_count:
            notes.append("当前没有已确认有库存的款式，请以购买页为准。")
        if unknown_stock_count:
            notes.append(f"有 {unknown_stock_count} 个款式未返回可识别的库存数字，请以购买页为准。")
    if quantity_adjust is False:
        notes.append("平台提示该商品每次最多购买 1 件。")
    return notes


def _review_rating(rate_code: int | None) -> str:
    if rate_code is None:
        return "unknown"
    return "positive" if rate_code >= 1 else "negative"


def _review_role(tags: list[str]) -> str | None:
    if any("买家" in tag for tag in tags):
        return "buyer"
    if any("卖家" in tag for tag in tags):
        return "seller"
    return None


def _parse_rate_tags(raw: Any) -> list[str]:
    entries = raw if isinstance(raw, list) else []
    tags: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            text = _clean_text(entry)
        elif isinstance(entry, dict):
            text = _clean_text(entry.get("text") or entry.get("tagName") or entry.get("name") or "")
        else:
            continue
        if text and text not in tags:
            tags.append(text)
    return tags


def _normalize_url_list(raw: Any) -> list[str]:
    entries = raw if isinstance(raw, list) else [raw] if isinstance(raw, str) else []
    urls: list[str] = []
    for entry in entries:
        if isinstance(entry, dict):
            value = entry.get("url") or entry.get("picUrl") or entry.get("src") or ""
        else:
            value = entry
        url = _normalize_url(_to_str(value))
        if url and url not in urls:
            urls.append(url)
    return urls


def _parse_review_dimensions(raw: Any) -> list[ReviewDimension]:
    entries = raw if isinstance(raw, list) else []
    dimensions: list[ReviewDimension] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        tag = _clean_text(entry.get("tag") or entry.get("name") or "") or None
        description = _clean_text(entry.get("desc") or entry.get("description") or "") or None
        if tag or description:
            dimensions.append(ReviewDimension(tag=tag, description=description))
    return dimensions


def _parse_review_appends(raw: Any) -> list[ReviewAppend]:
    entries = raw if isinstance(raw, list) else []
    appends: list[ReviewAppend] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        content = _clean_multiline(entry.get("feedback") or entry.get("content") or "") or None
        images = _normalize_url_list(entry.get("picUrls") or entry.get("pictCdnUrlList"))
        label = _clean_text(entry.get("desc") or "") or None
        if content or images:
            appends.append(ReviewAppend(label=label, content=content, images=images))
    return appends


def _parse_review_follow_up(raw: Any) -> ReviewFollowUp | None:
    if not isinstance(raw, dict):
        return None
    content = _clean_multiline(raw.get("feedback") or "") or None
    images = _normalize_url_list(raw.get("picUrls") or raw.get("pictCdnUrlList"))
    if not content and not images:
        return None
    tags = _parse_rate_tags(raw.get("rateTagList"))
    return ReviewFollowUp(
        content=content,
        created_at=_clean_text(raw.get("gmtCreate") or "") or None,
        role=_review_role(tags),
        tags=tags,
        images=images,
    )


def _parse_seller(
    seller_raw: dict[str, Any],
    extra: dict[str, Any] | None = None,
) -> SellerInfo:
    remark_raw = seller_raw.get("remarkDO")
    remark = remark_raw if isinstance(remark_raw, dict) else {}
    good_count = _to_int(remark.get("sellerGoodRemarkCnt"))
    default_count = _to_int(remark.get("sellerDefaultRemarkCnt"))
    bad_count = _to_int(remark.get("sellerBadRemarkCnt"))

    good_rate = _clean_text(seller_raw.get("newGoodRatioRate") or "") or None
    if good_rate is None and good_count is not None:
        total = (good_count or 0) + (default_count or 0) + (bad_count or 0)
        if total > 0:
            rate = (good_count or 0) / total * 100
            good_rate = f"{rate:.0f}%" if abs(rate - round(rate)) < 0.05 else f"{rate:.1f}%"

    level_info = seller_raw.get("zhimaLevelInfo")
    zhima_level = None
    if isinstance(level_info, dict):
        zhima_level = _clean_text(level_info.get("levelName") or "") or None
    elif level_info:
        zhima_level = _clean_text(level_info) or None

    credit_raw = seller_raw.get("idleFishCreditTag")
    credit_badge = _parse_badge(credit_raw) if isinstance(credit_raw, dict) else None

    badges: list[DetailBadge] = []
    seen_badges: set[tuple[str | None, str | None]] = set()
    for field in ("identityTags", "levelTags", "sellerInfoTags", "sellerBizTags"):
        entries = seller_raw.get(field)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            badge = _parse_badge(entry)
            if badge is None:
                continue
            marker = (badge.text, badge.image_url)
            if marker in seen_badges:
                continue
            seen_badges.add(marker)
            badges.append(badge)

    return SellerInfo(
        id=_to_str(seller_raw.get("sellerId")) or None,
        nick=_clean_text(seller_raw.get("nick") or "") or None,
        avatar_url=_normalize_url(_to_str(seller_raw.get("portraitUrl") or "")) or None,
        city=_clean_text(seller_raw.get("city") or "") or None,
        publish_city=_clean_text(seller_raw.get("publishCity") or "") or None,
        signature=_clean_multiline(seller_raw.get("signature") or "") or None,
        summary=_clean_multiline(seller_raw.get("xianyuSummary") or "") or None,
        registered_days=_to_int(seller_raw.get("userRegDay")),
        sold_count=_to_int(seller_raw.get("hasSoldNumInteger")),
        item_count=_to_int(seller_raw.get("itemCount")),
        good_rate=good_rate,
        good_review_count=good_count,
        default_review_count=default_count,
        bad_review_count=bad_count,
        reply_rate=_clean_text(seller_raw.get("replyRatio24h") or "") or None,
        reply_interval=_clean_text(seller_raw.get("replyInterval") or "") or None,
        avg_reply_30d=_to_float(seller_raw.get("avgReply30dLong")),
        last_visit=_clean_text(seller_raw.get("lastVisitTime") or "") or None,
        zhima_auth=(seller_raw.get("zhimaAuth") if isinstance(seller_raw.get("zhimaAuth"), bool) else None),
        zhima_level=zhima_level,
        badges=badges,
        credit_badge=credit_badge,
        extra=extra or {},
    )


def _parse_badge(entry: Any) -> DetailBadge | None:
    if isinstance(entry, str):
        text = _clean_text(entry) or None
        return DetailBadge(text=text) if text else None
    if not isinstance(entry, dict):
        return None
    text = (
        _clean_text(entry.get("text") or entry.get("title") or entry.get("name") or entry.get("label") or "")
        or None
    )
    image_url = (
        _normalize_url(_to_str(entry.get("iconUrl") or entry.get("icon") or entry.get("imageUrl") or ""))
        or None
    )
    link = (
        _normalize_url(_to_str(entry.get("link") or entry.get("jumpLink") or entry.get("url") or "")) or None
    )
    if text is None and image_url is None:
        return None
    return DetailBadge(text=text, image_url=image_url, link=link)


def _collect_detail_tags(item: dict[str, Any], desc_tag: str | None) -> list[str]:
    tags: list[str] = []
    for field in (
        "recommendTagList",
        "commonTags",
        "itemLabelExtList",
        "priceTextTags",
        "priceRelativeTags",
        "descRelativeTags",
    ):
        for tag in _extract_tags(item.get(field), limit=None):
            if tag not in tags:
                tags.append(tag)
    if desc_tag and desc_tag != "钱币掌眼服务" and desc_tag not in tags:
        tags.append(desc_tag)
    return tags


def _find_condition(attributes: list[ItemAttribute], desc_tag: str | None) -> str | None:
    if desc_tag and desc_tag != "钱币掌眼服务":
        return desc_tag
    for attribute in attributes:
        if "成色" in attribute.name or attribute.name.lower() in {"condition", "grade"}:
            return attribute.value
    return None


def _status_text(status: str | None, status_code: int | None) -> str | None:
    mapping = {
        "ONLINE": "在售",
        "在线": "在售",
        "在售": "在售",
        "BOUGHT": "已售出",
        "卖掉了": "已售出",
        "已售出": "已售出",
        "OFFLINE": "已下架",
        "已下架": "已下架",
    }
    if status:
        return mapping.get(status.upper(), mapping.get(status, status))
    if status_code == 0:
        return "在售"
    return None


def _parse_timestamp(value: Any) -> datetime | None:
    number = _to_int(value)
    if number is None or number <= 0:
        return None
    if number > 100_000_000_000:
        number = number // 1000
    try:
        return datetime.fromtimestamp(number, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _clean_multiline(value: Any) -> str:
    text = _to_str(value)
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|h[1-6])>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    lines = [
        re.sub(r"[ \t\u00a0]+", " ", line).strip()
        for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _rich_text_to_plain(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ""
        if text[0] in "[{":
            try:
                parsed = json.loads(text)
            except ValueError:
                return _clean_multiline(text)
            if isinstance(parsed, (dict, list)):
                return _rich_text_to_plain(parsed)
        return _clean_multiline(text)

    parts: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, str):
            parts.append(node)
            return
        if isinstance(node, list):
            for child in node:
                walk(child)
            return
        if not isinstance(node, dict):
            return
        text = node.get("text")
        if isinstance(text, str):
            parts.append(text)
        content = node.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, (dict, list)):
            walk(content)
        children = node.get("children")
        if isinstance(children, (dict, list)):
            walk(children)
        node_type = str(node.get("type") or "").lower()
        if node_type in {
            "paragraph",
            "p",
            "div",
            "li",
            "list-item",
            "heading",
            "h1",
            "h2",
            "h3",
            "break",
            "br",
        }:
            parts.append("\n")

    walk(value)
    return _clean_multiline("".join(parts))


def _make_public_extra(source: dict[str, Any], drop_keys: frozenset[str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in source.items():
        if not isinstance(key, str) or key in drop_keys or _is_private_key(key):
            continue
        result[key] = _sanitize_public_data(value)
    return result


def _sanitize_public_data(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _sanitize_public_data(item)
            for key, item in value.items()
            if isinstance(key, str) and not _is_private_key(key)
        }
    if isinstance(value, list):
        return [_sanitize_public_data(item) for item in value]
    return value


def _is_private_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    if not normalized:
        return False
    if normalized in _PRIVATE_EXACT_KEYS:
        return True
    if normalized in {"trackparams", "trackinfo"}:
        return True
    if normalized in {"sharedata"} or normalized.endswith(
        ("reporturl", "shareurl", "createorderurl", "orderurl")
    ):
        return True
    return any(token in normalized for token in _PRIVATE_KEY_TOKENS)


def _find_total(data: dict[str, Any]) -> int | None:
    candidates: list[Any] = []
    result_info = data.get("resultInfo")
    if isinstance(result_info, dict):
        control = result_info.get("searchResControlFields")
        if isinstance(control, dict):
            candidates.extend([control.get("numFound"), control.get("total")])
        candidates.extend([result_info.get("numFound"), result_info.get("total")])
    candidates.extend([data.get("total"), data.get("numFound")])
    for value in candidates:
        number = _to_int(value)
        if number is not None:
            return number
    return None


def _parse_price(value: Any) -> float | None:
    """兼容价格分段数组、数字和 ``¥1,299`` 文本。"""

    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = re.search(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(万|亿)?", value)
        if not match:
            return None
        number = float(match.group(1).replace(",", ""))
        multiplier = {"万": 10_000, "亿": 100_000_000}.get(match.group(2) or "", 1)
        return number * multiplier
    if isinstance(value, list):
        text = "".join(_to_str(part.get("text") if isinstance(part, dict) else part) for part in value)
        return _parse_price(text)
    if isinstance(value, dict):
        for key in ("value", "price", "text", "amount"):
            if key in value:
                result = _parse_price(value[key])
                if result is not None:
                    return result
    return None


def _extract_tags(raw: Any, *, limit: int | None = 8) -> list[str]:
    tags: list[str] = []
    for value in _walk_tag_values(raw):
        cleaned = _clean_text(value)
        if cleaned and len(cleaned) <= 30 and cleaned not in tags:
            tags.append(cleaned)
        if limit is not None and len(tags) >= limit:
            break
    return tags


def _walk_tag_values(raw: Any) -> Iterable[str]:
    if raw is None:
        return
    if isinstance(raw, str):
        yield raw
        return
    if isinstance(raw, (int, float)):
        return
    if isinstance(raw, list):
        for entry in raw:
            yield from _walk_tag_values(entry)
        return
    if isinstance(raw, dict):
        for key in _TAG_TEXT_KEYS:
            if key in raw:
                value = raw[key]
                if isinstance(value, str):
                    yield value
                else:
                    yield from _walk_tag_values(value)
        for key, value in raw.items():
            # fishTags 常见结构为 {"r1": [...], "r2": [...]}，值也可能是字符串。
            if key in _TAG_TEXT_KEYS:
                continue
            if isinstance(value, (list, dict)):
                yield from _walk_tag_values(value)
            elif isinstance(value, str) and key.lower() in {"tag", "content"}:
                yield value


def _clean_text(value: Any) -> str:
    text = _to_str(value)
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _normalize_url(value: str) -> str | None:
    if not value:
        return None
    if value.startswith("//"):
        return "https:" + value
    if value.startswith("http://") or value.startswith("https://"):
        return value
    if value.startswith("/"):
        return "https://www.goofish.com" + value
    return value


def _to_str(value: Any) -> str:
    if value is None or isinstance(value, (dict, list)):
        return ""
    return str(value).strip()


def _to_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


def _optional_bool(value: Any) -> bool | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _to_bool(value)


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _first_text(*values: Any) -> str | None:
    for value in values:
        cleaned = _clean_text(value or "")
        if cleaned:
            return cleaned
    return None
