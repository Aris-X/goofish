from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from xianyu_crawler.analysis import compare_details, summarize_item, summarize_items
from xianyu_crawler.models import DetailImage, Item, ItemAttribute, ItemDetail, SellerInfo


def _item(
    item_id: str,
    price: float | None,
    *,
    location: str | None = None,
    tags: list[str] | None = None,
) -> Item:
    return Item(
        id=item_id,
        title=f"商品 {item_id}",
        price=price,
        url=f"https://www.goofish.com/item?id={item_id}",
        location=location,
        tags=tags or [],
    )


def _detail(
    item_id: str,
    price: float | None,
    *,
    category_id: str | None = "c1",
    condition: str | None = "九成新",
    attributes: list[tuple[str, str]] | None = None,
    **kwargs,
) -> ItemDetail:
    return ItemDetail(
        id=item_id,
        title=f"商品 {item_id}",
        url=f"https://www.goofish.com/item?id={item_id}",
        price=price,
        category_id=category_id,
        condition=condition,
        attributes=[ItemAttribute(name=name, value=value) for name, value in attributes or []],
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        **kwargs,
    )


def test_summarize_items_handles_missing_zero_and_quantiles() -> None:
    insights = summarize_items(
        [
            _item("1", 10.0, location="杭州", tags=["包邮", "包邮"]),
            _item("2", 20.0, location="上海", tags=["验货宝"]),
            _item("3", None, location="杭州"),
            _item("4", 0.0),
        ],
        truncated=True,
    )

    assert insights.sample_size == 4
    assert insights.truncated is True
    assert insights.price.used == 2
    assert insights.price.missing == 1
    assert insights.price.non_positive == 1
    assert insights.price.min == 10.0
    assert insights.price.q1 == 12.5
    assert insights.price.median == 15.0
    assert insights.price.q3 == 17.5
    assert insights.price.max == 20.0
    assert insights.price.mean == 15.0
    assert insights.price.lower_fence is None
    assert [(group.name, group.count) for group in insights.locations] == [("杭州", 2), ("上海", 1)]
    assert [(group.name, group.count) for group in insights.tags] == [("包邮", 1), ("验货宝", 1)]
    assert any("截断" in note for note in insights.notes)
    assert any("款式" in note for note in insights.notes)


def test_summarize_items_finds_outliers_only_with_enough_sample() -> None:
    four = summarize_items([_item(str(index), price) for index, price in enumerate([10, 10, 10, 100])])
    assert four.price.lower_fence == 10.0 - 1.5 * 22.5
    assert four.price.above_ids == ["3"]
    assert four.price.below_ids == []

    three = summarize_items([_item(str(index), price) for index, price in enumerate([10, 20, 30])])
    assert three.price.upper_fence is None
    assert three.price.above_ids == []


def test_summarize_items_handles_empty_sample() -> None:
    insights = summarize_items([])
    assert insights.sample_size == 0
    assert insights.price.used == 0
    assert insights.price.median is None
    assert insights.locations == []
    assert any("没有" in note for note in insights.notes)


def test_summarize_item_computes_price_age_and_missing_fields() -> None:
    now = datetime(2026, 2, 1, tzinfo=UTC)
    detail = _detail(
        "11111",
        90.0,
        original_price=100.0,
        created_at=now - timedelta(days=10, hours=3),
        images=[DetailImage(url="https://img.example.com/a.jpg")],
        seller=SellerInfo(nick="卖家"),
    )

    insights = summarize_item(detail, now=now)

    assert insights.listing_age_days == 10
    assert insights.price.current == 90.0
    assert insights.price.original == 100.0
    assert insights.price.saving == 10.0
    assert insights.price.saving_percent == 10.0
    assert insights.price.is_range is False
    assert insights.image_count == 1
    assert insights.description_chars == 0
    assert "description" in insights.missing_fields
    assert "attributes" in insights.missing_fields
    assert "seller_metrics" in insights.missing_fields
    assert "price" not in insights.missing_fields
    assert any("参考价" in note for note in insights.notes)
    assert any("多款式" in note for note in insights.notes)


def test_summarize_item_marks_price_range_and_future_created_at() -> None:
    now = datetime(2026, 2, 1, tzinfo=UTC)
    detail = _detail(
        "11111",
        50.0,
        min_price=50.0,
        max_price=100.0,
        created_at=now + timedelta(days=1),
    )

    insights = summarize_item(detail, now=now)

    assert insights.price.is_range is True
    assert insights.price.range_min == 50.0
    assert insights.price.range_max == 100.0
    assert insights.listing_age_days == 0
    assert any("晚于当前时间" in note for note in insights.notes)
    assert any("区间" in note for note in insights.notes)


def test_compare_details_reports_price_attributes_and_caveats() -> None:
    first = _detail(
        "11111",
        100.0,
        attributes=[("颜色", "黑"), ("容量", "256G")],
        images=[DetailImage(url="https://img.example.com/a.jpg")],
        seller=SellerInfo(registered_days=100),
    )
    second = _detail(
        "22222",
        80.0,
        attributes=[("颜色", "白"), ("保修", "有")],
        seller=SellerInfo(registered_days=None),
    )

    comparison = compare_details([first, second])

    assert [entry.item_id for entry in comparison.price.ranking] == ["22222", "11111"]
    assert comparison.price.ranking[0].price == 80.0
    assert comparison.price.spread is not None
    assert comparison.price.spread.difference == 20.0
    assert comparison.price.spread.percent == 25.0
    assert comparison.attributes.differing == ["颜色"]
    assert set(comparison.attributes.partial) == {"容量", "保修"}
    assert comparison.attributes.shared == []

    fields = {field.field: field for field in comparison.fields}
    assert fields["condition"].all_equal is True
    assert fields["image_count"].all_equal is False
    assert fields["seller_registered_days"].present_count == 1
    assert any("只在部分商品" in caveat for caveat in comparison.caveats)
    assert any("款式" in caveat for caveat in comparison.caveats)


def test_compare_details_excludes_ranges_and_warns_about_different_categories() -> None:
    ranged = _detail(
        "11111",
        50.0,
        min_price=50.0,
        max_price=150.0,
        category_id="c1",
        condition="九成新",
    )
    missing = _detail("22222", None, category_id="c2", condition="全新")

    comparison = compare_details([ranged, missing])

    assert comparison.price.ranking == []
    assert comparison.price.spread is None
    assert {entry.item_id for entry in comparison.price.unranked} == {"11111", "22222"}
    assert any("分类不一致" in caveat for caveat in comparison.caveats)
    assert any("成色不一致" in caveat for caveat in comparison.caveats)
    assert any("缺少单值正数价格" in caveat for caveat in comparison.caveats)


def test_compare_details_requires_two_unique_items() -> None:
    detail = _detail("11111", 10.0)
    with pytest.raises(ValueError):
        compare_details([detail, detail])
    with pytest.raises(ValueError):
        compare_details([detail])
