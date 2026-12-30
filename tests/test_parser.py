from __future__ import annotations

import copy

import pytest

from xianyu_crawler.parser import (
    _parse_price,
    build_detail_data,
    build_search_data,
    parse_item_detail,
    parse_search_item,
    parse_search_response,
)


def test_default_search_payload_matches_frontend_contract() -> None:
    data = build_search_data("iPhone 15", page=2, page_size=20)

    assert data["pageNumber"] == 2
    assert data["keyword"] == "iPhone 15"
    assert data["rowsPerPage"] == 20
    assert data["fromFilter"] is False
    assert data["searchReqFromPage"] == "pcSearch"
    assert data["propValueStr"] == {}
    assert data["sortField"] == ""
    assert data["sortValue"] == ""
    assert data["extraFilterValue"] == "{}"
    assert data["userPositionJson"] == "{}"


def test_sort_and_price_filters_are_combined() -> None:
    data = build_search_data(
        "键盘",
        sort="newest",
        min_price=100,
        max_price=299.5,
    )

    assert data["fromFilter"] is True
    assert data["propValueStr"] == {"searchFilter": "publishDays:3;priceRange:100,299.5;"}


@pytest.mark.parametrize(
    ("sort", "sort_field", "sort_value"),
    [
        ("price_asc", "price", "asc"),
        ("price_desc", "price", "desc"),
        ("reduce", "reduce", "desc"),
    ],
)
def test_price_sorts(sort: str, sort_field: str, sort_value: str) -> None:
    data = build_search_data("相机", sort=sort)
    assert data["fromFilter"] is True
    assert data["sortField"] == sort_field
    assert data["sortValue"] == sort_value


def test_price_filter_with_only_one_bound() -> None:
    assert build_search_data("耳机", max_price=500)["propValueStr"] == {"searchFilter": "priceRange:,500;"}
    assert build_search_data("耳机", min_price=100)["propValueStr"] == {"searchFilter": "priceRange:100,;"}


def test_build_search_data_rejects_unknown_sort() -> None:
    with pytest.raises(ValueError, match="排序"):
        build_search_data("手机", sort="most_expensive")


def test_build_detail_data_matches_frontend_contract() -> None:
    assert build_detail_data(" 1234567890123 ") == {"itemId": "1234567890123"}
    with pytest.raises(ValueError, match="商品 ID"):
        build_detail_data("not-a-number")


def test_parse_item_detail_extracts_public_fields(detail_payload) -> None:
    detail = parse_item_detail(detail_payload, item_id="1234567890123")

    assert detail.id == "1234567890123"
    assert detail.title == "iPhone 15 Pro 256G 国行 原色钛金属"
    assert detail.url == "https://www.goofish.com/item?id=1234567890123"
    assert detail.price == 4899.0
    assert detail.price_text == "¥4899"
    assert detail.original_price == 5999.0
    assert detail.promotion_price == 4899.0
    assert detail.promotion_name == "限时降价"
    assert detail.promotion_desc == "比发布时便宜 100 元"
    assert detail.promotion_tag == "已降价"
    assert detail.shipping == "0.00"
    assert detail.quantity == 1
    assert detail.sold_count == 2
    assert detail.status == "在线"
    assert detail.status_text == "在售"
    assert detail.condition == "几乎全新"
    assert detail.location == "广东 深圳"
    assert detail.category_id == "50023914"
    assert detail.description == "国行正品，电池健康 98%\n支持验货宝"
    assert detail.browse_count == 123
    assert detail.want_count == 10
    assert detail.want_count_unit == "人想要"
    assert detail.collect_count == 7
    assert detail.favor_count == 99
    assert detail.interact_favor_count == 3
    assert detail.appraisal_title == "验货宝"
    assert detail.appraisal_description == "平台验货后发货"
    assert detail.appraisal_benefit == "先验后发"
    assert detail.created_at is not None
    assert detail.created_at.year == 2023
    assert detail.created_at.tzinfo is not None

    assert [image.url for image in detail.images] == [
        "https://img.alicdn.com/bao/uploaded/detail-1.jpg",
        "https://img.alicdn.com/bao/uploaded/detail-2.jpg",
    ]
    first_image = detail.images[0]
    assert first_image.is_main is True
    assert first_image.width == 1200
    assert first_image.height == 900
    assert first_image.type == 0
    assert first_image.photo_search_url == "https://img.alicdn.com/photo-search-1"
    assert detail.video_url == "https://cloud.video.taobao.com/play/u/1/p/1/e/6/t/1/abc.mp4"

    assert detail.tags == [
        "验货宝",
        "包邮",
        "Apple/苹果",
        "国行",
        "30人想要",
        "累计降价10%",
        "个人闲置",
        "几乎全新",
    ]
    assert [(attribute.name, attribute.value) for attribute in detail.attributes] == [
        ("成色", "几乎全新"),
        ("品牌", "Apple/苹果"),
    ]

    seller = detail.seller
    assert seller.id == "2200000001"
    assert seller.nick == "测试卖家"
    assert seller.avatar_url == "https://img.alicdn.com/avatar.jpg"
    assert seller.city == "广东"
    assert seller.publish_city == "广东 深圳"
    assert seller.signature == "仅支持平台交易"
    assert seller.summary == "卖家摘要"
    assert seller.registered_days == 1234
    assert seller.sold_count == 56
    assert seller.item_count == 3
    assert seller.good_rate == "99%"
    assert seller.good_review_count == 100
    assert seller.default_review_count == 2
    assert seller.bad_review_count == 1
    assert seller.reply_rate == "95%"
    assert seller.reply_interval == "10分钟"
    assert seller.avg_reply_30d == 12.5
    assert seller.last_visit == "刚刚来过"
    assert seller.zhima_auth is True
    assert seller.zhima_level == "信用极好"
    assert [badge.text for badge in seller.badges] == [
        "实名认证",
        None,
        "百分百好评",
        "专业卖家",
    ]
    assert seller.credit_badge is not None
    assert seller.credit_badge.image_url == "https://img.alicdn.com/credit.png"

    # 未结构化的公开字段仍保留；买家、联系方式、跟踪参数不返回。
    item_extra = detail.extra["item"]
    assert item_extra["somePublicField"] == {
        "label": "公开字段",
        "nested": {"note": "保留"},
    }
    assert "appraiseInfo" in item_extra
    assert "title" not in item_extra
    assert "trackParams" not in item_extra
    assert "reportUrl" not in item_extra
    assert "shareData" not in item_extra
    assert "imageInfos" not in item_extra
    assert "cpvLabels" not in item_extra

    seller_extra = detail.extra["seller"]
    assert "sellerItems" in seller_extra
    assert seller_extra["sellerItems"][0]["text"] == "其他商品"
    assert "trackParams" not in seller_extra["sellerItems"][0]
    assert "trackParams" not in seller_extra
    assert "phone" not in seller_extra

    response_extra = detail.extra["response"]
    assert response_extra["serverTime"] == "1700000000000"
    assert response_extra["commerceDO"] == {"price": "4999"}
    assert "buyerDO" not in response_extra
    assert "b2cBuyerDO" not in response_extra
    assert "trackParams" not in response_extra
    assert "configInfo" not in response_extra
    assert "itemDO" not in response_extra
    assert "sellerDO" not in response_extra


def test_parse_item_detail_supports_nested_response_shape(detail_payload) -> None:
    nested = {
        "ret": ["SUCCESS::调用成功"],
        "data": {
            "itemDetailDO": detail_payload["data"],
            "serverTime": "1700000000001",
        },
    }
    detail = parse_item_detail(nested, item_id="1234567890123")

    assert detail.title == "iPhone 15 Pro 256G 国行 原色钛金属"
    assert detail.extra["response"]["serverTime"] == "1700000000001"
    assert "itemDetailDO" not in detail.extra["response"]
    assert "itemDO" not in detail.extra["response"]


def test_parse_item_detail_uses_rich_text_when_desc_missing(detail_payload) -> None:
    payload = copy.deepcopy(detail_payload)
    payload["data"]["itemDO"].pop("desc")

    detail = parse_item_detail(payload, item_id="1234567890123")

    assert detail.description == "富文本描述第一段\n富文本描述第二段"
    # 原始富文本结构仍保留在 extra 中。
    assert "richTextDesc" in detail.extra["item"]


def test_parse_item_detail_price_variants(detail_payload) -> None:
    payload = copy.deepcopy(detail_payload)
    item = payload["data"]["itemDO"]
    item["minPrice"] = "100"
    item["maxPrice"] = "200"
    item["promotionPriceDO"] = {}
    range_detail = parse_item_detail(payload, item_id="1234567890123")
    assert range_detail.price == 100.0
    assert range_detail.price_text == "¥100 - 200"

    item = copy.deepcopy(detail_payload["data"]["itemDO"])
    item["soldPrice"] = "0"
    item["promotionPriceDO"] = {}
    item["priceUnit"] = "/件"
    free_payload = {"ret": ["SUCCESS::调用成功"], "data": {"itemDO": item}}
    free_detail = parse_item_detail(free_payload, item_id="1234567890123")
    assert free_detail.price == 0.0
    assert free_detail.price_text == "免费送"

    item = copy.deepcopy(detail_payload["data"]["itemDO"])
    item["defaultPriceDesc"] = "价格面议"
    item["promotionPriceDO"] = {}
    note_detail = parse_item_detail(
        {"ret": ["SUCCESS::调用成功"], "data": {"itemDO": item}},
        item_id="1234567890123",
    )
    assert note_detail.price_text == "价格面议"
    assert note_detail.price_note == "价格面议"


def test_parse_item_detail_requires_item_do() -> None:
    with pytest.raises(ValueError, match="itemDO"):
        parse_item_detail(
            {"ret": ["SUCCESS::调用成功"], "data": {"sellerDO": {}}},
            item_id="1234567890123",
        )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (1999, 1999.0),
        ("¥1,299.50", 1299.5),
        ("¥1.2万", pytest.approx(12000.0)),
        ("2.05亿", pytest.approx(205000000.0)),
        ("<span>¥</span>88", 88.0),
        ([{"type": "integer", "text": "12"}, {"type": "decimal", "text": ".5"}], 12.5),
        ({"price": "66"}, 66.0),
        (None, None),
        ("面议", None),
    ],
)
def test_price_parsing(raw: object, expected: float | None) -> None:
    assert _parse_price(raw) == expected


def test_parse_search_response_filters_duplicates_and_extracts_fields(
    search_payload,
) -> None:
    result = parse_search_response(
        search_payload,
        keyword="iPhone 15",
        page=1,
        page_size=2,
        pages_fetched=1,
        elapsed_ms=123,
    )

    assert result.keyword == "iPhone 15"
    assert result.page == 1
    assert result.page_size == 2
    assert result.pages_fetched == 1
    assert result.total == 59
    assert result.has_more is True
    assert result.elapsed_ms == 123
    assert result.fetched_at.tzinfo is not None
    assert [item.id for item in result.items] == ["111", "222"]

    first, second = result.items
    assert first.title == "iPhone 15 Pro 256G 国行"
    assert first.price == 4999.0
    assert first.price_text == "¥4999"
    assert first.location == "广东 深圳"
    assert first.image_url == "https://img.alicdn.com/bao/uploaded/item-111.jpg"
    assert first.url == "https://www.goofish.com/item?id=111"
    assert first.category_id == "50023914"
    assert first.tags[:3] == ["包邮", "验货宝", "个人闲置"]
    assert len(first.tags) == len(set(first.tags))

    assert second.title == "机械键盘 87 键"
    assert second.price == 88.5
    assert second.price_text == "¥88.50"
    assert second.location == "浙江 杭州"
    assert second.tags == []


def test_last_page_has_no_more(search_payload) -> None:
    result = parse_search_response(
        search_payload,
        keyword="iPhone 15",
        page=30,
        page_size=2,
    )
    assert result.has_more is False


def test_missing_total_falls_back_to_page_size(search_payload) -> None:
    search_payload["data"].pop("resultInfo")
    result = parse_search_response(
        search_payload,
        keyword="iPhone 15",
        page=1,
        page_size=2,
    )
    assert result.total is None
    assert result.has_more is True


def test_parse_search_item_returns_none_for_empty_entry() -> None:
    assert parse_search_item({}) is None
    assert parse_search_item("not-a-dict") is None
