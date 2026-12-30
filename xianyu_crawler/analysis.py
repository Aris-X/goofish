"""基于已获取公开数据的本地统计与对比，不发起任何网络请求。"""

from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timezone
from statistics import fmean
from typing import Callable, Iterable, Sequence

from .models import (
    AttributeComparison,
    AttributeRow,
    ComparisonResult,
    FieldComparison,
    GroupCount,
    Item,
    ItemDetail,
    ItemInsights,
    ListingPriceInsight,
    PriceComparison,
    PriceRankEntry,
    PriceSpread,
    PriceSummary,
    SearchInsights,
    UnrankedPrice,
)

GROUP_LIMIT = 5
OUTLIER_MIN_SAMPLE = 4


def _money(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def _percent(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def _finite(value: float | int | None) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _positive_price(value: float | int | None) -> float | None:
    number = _finite(value)
    return number if number is not None and number > 0 else None


def _quantile(sorted_values: Sequence[float], fraction: float) -> float:
    """线性插值分位数（R-7），与常见统计工具默认行为一致。"""

    position = (len(sorted_values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def _price_summary(entries: Sequence[tuple[str, float | None]]) -> PriceSummary:
    used: list[tuple[str, float]] = []
    missing = 0
    non_positive = 0
    for item_id, raw_price in entries:
        price = _finite(raw_price)
        if price is None:
            missing += 1
        elif price <= 0:
            non_positive += 1
        else:
            used.append((item_id, price))

    summary = PriceSummary(
        sample_size=len(entries),
        used=len(used),
        missing=missing,
        non_positive=non_positive,
    )
    if not used:
        return summary

    values = sorted(price for _, price in used)
    q1 = _quantile(values, 0.25)
    median = _quantile(values, 0.5)
    q3 = _quantile(values, 0.75)
    summary.min = _money(values[0])
    summary.max = _money(values[-1])
    summary.q1 = _money(q1)
    summary.median = _money(median)
    summary.q3 = _money(q3)
    summary.mean = _money(fmean(values))
    summary.iqr = _money(q3 - q1)

    # 样本很少时四分位距没有稳定的异常值含义，不输出边界。
    if len(values) >= OUTLIER_MIN_SAMPLE:
        lower_fence = q1 - 1.5 * (q3 - q1)
        upper_fence = q3 + 1.5 * (q3 - q1)
        summary.lower_fence = _money(lower_fence)
        summary.upper_fence = _money(upper_fence)
        summary.below_ids = [item_id for item_id, price in used if price < lower_fence]
        summary.above_ids = [item_id for item_id, price in used if price > upper_fence]
    return summary


def _group_counts(values: Iterable[str], limit: int = GROUP_LIMIT) -> tuple[list[GroupCount], int]:
    counter = Counter(value for value in values if value)
    ordered = sorted(counter.items(), key=lambda entry: (-entry[1], entry[0]))
    top = [GroupCount(name=name, count=count) for name, count in ordered[:limit]]
    other = sum(count for _, count in ordered[limit:])
    return top, other


def summarize_items(items: Sequence[Item], *, truncated: bool = False) -> SearchInsights:
    """汇总本次实际返回的商品样本；不推断样本之外的行情。"""

    locations: list[str] = []
    tags: list[str] = []
    for item in items:
        if item.location:
            locations.append(item.location)
        tags.extend(dict.fromkeys(item.tags))

    location_counts, location_other = _group_counts(locations)
    tag_counts, tag_other = _group_counts(tags)
    price = _price_summary([(item.id, item.price) for item in items])

    notes = [
        f"统计仅覆盖本次返回的 {len(items)} 件商品，不代表闲鱼全站或全部搜索结果。",
        "搜索卡片的标题、主图和标价可能只对应多款式商品中的某一款；不能据此确定实际款式价格或库存。",
    ]
    if truncated:
        notes.append("本次结果已按返回上限截断，统计只针对截断后的样本。")
    if price.used == 0:
        notes.append("样本中没有可用于价格统计的单值正数价格。")
    elif price.used < OUTLIER_MIN_SAMPLE:
        notes.append("有效价格少于 4 件，未计算异常值边界。")

    return SearchInsights(
        sample_size=len(items),
        truncated=truncated,
        price=price,
        locations=location_counts,
        locations_other=location_other,
        tags=tag_counts,
        tags_other=tag_other,
        notes=notes,
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _listing_age(created_at: datetime | None, now: datetime) -> int | None:
    if created_at is None:
        return None
    seconds = (_as_utc(now) - _as_utc(created_at)).total_seconds()
    return max(0, int(seconds // 86400))


def summarize_item(detail: ItemDetail, *, now: datetime | None = None) -> ItemInsights:
    """为单件详情生成派生信息和数据缺口，不把缺失值当成负面结论。"""

    current = _positive_price(detail.price)
    original = _positive_price(detail.original_price)
    saving: float | None = None
    saving_percent: float | None = None
    if current is not None and original is not None:
        saving = _money(original - current)
        saving_percent = _percent((original - current) / original * 100)

    is_range = bool(
        detail.min_price is not None and detail.max_price is not None and detail.max_price > detail.min_price
    )

    missing: list[str] = []
    if current is None:
        missing.append("price")
    if not detail.description:
        missing.append("description")
    if not detail.images:
        missing.append("images")
    if not detail.attributes:
        missing.append("attributes")
    if not detail.tags:
        missing.append("tags")
    seller = detail.seller
    seller_metrics = (
        seller.registered_days,
        seller.sold_count,
        seller.item_count,
        seller.good_rate,
        seller.reply_rate,
    )
    if all(metric is None for metric in seller_metrics):
        missing.append("seller_metrics")

    notes: list[str] = []
    if current is None:
        notes.append("页面未给出可用的当前售价。")
    if original is not None:
        notes.append("原价为页面展示的参考价，实际价格以当前售价为准。")
    if is_range:
        notes.append("商品价格为区间，不应视为单一价格直接参与排名。")
    if not detail.description:
        notes.append("页面未提供文字描述。")
    if not detail.images:
        notes.append("页面未提供图片。")
    if not detail.attributes:
        notes.append("页面未提供商品属性。")
    notes.append(
        "页面标题、主图和标价可能只对应多款式商品中的某一款；不能仅凭标题判断该价格对应的物品或库存。"
    )

    reference_now = now or datetime.now(timezone.utc)
    if detail.created_at is not None and _as_utc(detail.created_at) > _as_utc(reference_now):
        notes.append("页面发布时间晚于当前时间，发布天数按 0 天处理。")

    return ItemInsights(
        listing_age_days=_listing_age(detail.created_at, reference_now),
        created_at=detail.created_at,
        price=ListingPriceInsight(
            current=current,
            original=original,
            saving=saving,
            saving_percent=saving_percent,
            is_range=is_range,
            range_min=_money(_positive_price(detail.min_price)),
            range_max=_money(_positive_price(detail.max_price)),
        ),
        description_chars=len(detail.description or ""),
        image_count=len(detail.images),
        has_video=bool(detail.video_url),
        attribute_count=len(detail.attributes),
        tag_count=len(detail.tags),
        missing_fields=missing,
        notes=notes,
    )


def _single_price(detail: ItemDetail) -> tuple[float | None, str | None]:
    current = _positive_price(detail.price)
    is_range = bool(
        detail.min_price is not None and detail.max_price is not None and detail.max_price > detail.min_price
    )
    if is_range:
        return None, "价格是一个区间，不能作为单值参与排名"
    if current is None:
        return None, "缺少可用的正数价格"
    return current, None


def _compare_prices(details: Sequence[ItemDetail]) -> PriceComparison:
    ranking_entries: list[tuple[float, str, ItemDetail]] = []
    unranked: list[UnrankedPrice] = []
    for detail in details:
        price, reason = _single_price(detail)
        if price is None:
            unranked.append(UnrankedPrice(item_id=detail.id, reason=reason or "缺少可用价格"))
        else:
            ranking_entries.append((price, detail.id, detail))

    ranking_entries.sort(key=lambda entry: (entry[0], entry[1]))
    ranking = [
        PriceRankEntry(rank=index, item_id=detail.id, title=detail.title, price=_money(price) or 0.0)
        for index, (price, _, detail) in enumerate(ranking_entries, start=1)
    ]

    spread: PriceSpread | None = None
    if len(ranking_entries) >= 2:
        low, _, low_detail = ranking_entries[0]
        high, _, high_detail = ranking_entries[-1]
        spread = PriceSpread(
            low_id=low_detail.id,
            high_id=high_detail.id,
            low=_money(low) or 0.0,
            high=_money(high) or 0.0,
            difference=_money(high - low) or 0.0,
            percent=_percent((high - low) / low * 100) if low > 0 else None,
        )

    return PriceComparison(ranking=ranking, unranked=unranked, spread=spread)


def _attributes_by_item(detail: ItemDetail) -> dict[str, str]:
    values: dict[str, str] = {}
    for attribute in detail.attributes:
        name = attribute.name.strip()
        value = attribute.value.strip()
        if not name or not value:
            continue
        current = values.get(name)
        if current is None:
            values[name] = value
            continue
        parts = [part.strip() for part in current.split(" / ")]
        if value not in parts:
            values[name] = f"{current} / {value}"
    return values


def _compare_attributes(details: Sequence[ItemDetail]) -> AttributeComparison:
    per_item = {detail.id: _attributes_by_item(detail) for detail in details}
    names: list[str] = []
    seen: set[str] = set()
    for detail in details:
        for name in per_item[detail.id]:
            if name not in seen:
                seen.add(name)
                names.append(name)

    rows: list[AttributeRow] = []
    shared: list[str] = []
    differing: list[str] = []
    partial: list[str] = []
    for name in names:
        values = {detail.id: per_item[detail.id].get(name) for detail in details}
        rows.append(AttributeRow(name=name, values=values))
        present = [value for value in values.values() if value is not None]
        if not present:
            continue
        if len(present) < len(details):
            partial.append(name)
        elif len(set(present)) == 1:
            shared.append(name)
        else:
            differing.append(name)

    return AttributeComparison(rows=rows, shared=shared, differing=differing, partial=partial)


def _field_values(
    details: Sequence[ItemDetail],
    getter: Callable[[ItemDetail], str | int | float | None],
) -> tuple[dict[str, str | int | float | None], int, bool]:
    values = {detail.id: getter(detail) for detail in details}
    present = [value for value in values.values() if value is not None]
    all_equal = len(present) == len(details) and len(set(present)) == 1
    return values, len(present), all_equal


def _compare_fields(details: Sequence[ItemDetail]) -> list[FieldComparison]:
    specifications: list[tuple[str, str, Callable[[ItemDetail], str | int | float | None]]] = [
        ("condition", "成色", lambda detail: detail.condition),
        ("shipping", "运费", lambda detail: detail.shipping),
        ("status_text", "商品状态", lambda detail: detail.status_text or detail.status),
        ("quantity", "数量", lambda detail: detail.quantity),
        ("location", "所在地", lambda detail: detail.location),
        ("category_id", "分类 ID", lambda detail: detail.category_id),
        ("original_price", "页面原价", lambda detail: _money(_positive_price(detail.original_price))),
        ("image_count", "图片数量", lambda detail: len(detail.images)),
        ("has_video", "是否有视频", lambda detail: "是" if detail.video_url else "否"),
        ("description_chars", "描述字数", lambda detail: len(detail.description or "")),
        ("seller_nick", "卖家", lambda detail: detail.seller.nick),
        ("seller_city", "卖家所在城市", lambda detail: detail.seller.city or detail.seller.publish_city),
        ("seller_registered_days", "卖家注册天数", lambda detail: detail.seller.registered_days),
        ("seller_sold_count", "卖家已售数量", lambda detail: detail.seller.sold_count),
        ("seller_good_rate", "卖家好评率", lambda detail: detail.seller.good_rate),
    ]

    fields: list[FieldComparison] = []
    for field, label, getter in specifications:
        values, present_count, all_equal = _field_values(details, getter)
        fields.append(
            FieldComparison(
                field=field,
                label=label,
                values=values,
                present_count=present_count,
                all_equal=all_equal,
            )
        )
    return fields


def compare_details(details: Sequence[ItemDetail]) -> ComparisonResult:
    """并排比较 2 件及以上不同商品的公开信息。"""

    unique: list[ItemDetail] = []
    seen: set[str] = set()
    for detail in details:
        if detail.id in seen:
            continue
        seen.add(detail.id)
        unique.append(detail)
    if len(unique) < 2:
        raise ValueError("至少需要两件不同的商品才能对比。")

    price = _compare_prices(unique)
    attributes = _compare_attributes(unique)
    fields = _compare_fields(unique)

    caveats: list[str] = []
    categories = {detail.category_id for detail in unique if detail.category_id}
    if len(categories) > 1:
        caveats.append("商品分类不一致，属性名称相近也不代表是同一类商品。")
    conditions = {detail.condition for detail in unique if detail.condition}
    if len(conditions) > 1:
        caveats.append("成色不一致，价格差异可能同时包含成色因素。")
    if price.unranked:
        caveats.append("部分商品缺少单值正数价格（缺失、零价或价格区间），未参与价格排名与价差计算。")
    partial_fields = [field.label for field in fields if 0 < field.present_count < len(unique)]
    if partial_fields:
        labels = "、".join(partial_fields)
        caveats.append(f"以下字段只在部分商品上有值，不能据此推断相同或不同：{labels}。")
    caveats.append(
        "价格对比使用页面标价，未核对可能存在的多款式（SKU）；"
        "标题、主图和价格可能对应不同款式，需先确认具体款式。"
    )

    return ComparisonResult(
        price=price,
        attributes=attributes,
        fields=fields,
        caveats=caveats,
    )
