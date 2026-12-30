"""MCP 服务：暴露登录状态、搜索、抓取、详情与本地分析工具。"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from . import __version__
from .analysis import compare_details, summarize_item, summarize_items
from .exceptions import XianyuError
from .models import ItemDetail, SearchQuery
from .service import XianyuService, normalize_item_id

logger = logging.getLogger(__name__)

INSTRUCTIONS = """\
本服务用于搜索闲鱼（Goofish）公开商品列表。使用前，用户必须先在本机启动 GUI
并用自己的账号登录闲鱼，或导入自己的登录 Cookie；凭据保存在本地会话文件中，
工具的返回值不包含 Cookie 或 token。

工具：
- get_login_status：查看登录是否就绪。
- search_items：按关键词搜索单页商品。
- crawl_items：连续抓取多页并去重，可限制返回条数。
- get_item_detail：获取单个商品的完整公开详情与卖家公开资料。
- get_item_details：一次获取最多 10 个商品的详情，适合查看搜索候选。
- compare_items：对比 2-5 个商品的价格、属性与公开字段。

搜索、抓取和详情响应中的 insights 都是基于本次已获取数据的本地计算。
价格统计只代表返回样本，不代表闲鱼整体行情；缺失字段不会被当成负面结论。
需要分析候选商品时，推荐顺序是：search_items/crawl_items → get_item_details
→ 对最终候选调用 compare_items。对比结果是客观差异，不要包装成“值得买”或
“是假货”等没有数据支撑的结论。

行为约束：
- 遇到 RGV587 请让用户在 GUI 中打开浏览器验证；验证窗口会先尝试自动处理滑块，失败后再手动完成。
- 详情接口触发人机校验后，服务会进入冷却并返回 risk_cooldown；不要在冷却期内反复调用，
  请提示用户在 GUI 的详情弹层中完成“在浏览器中验证”。
- get_item_details 与 compare_items 按顺序请求、最多 10/5 个商品，遇风控或登录失效会立即停止；
  不要用并行调用绕过限制。
- 请保持默认节流，不要并发高频抓取。
- 返回的 URL 指向闲鱼商品页，引用数据时请附上链接。
- 详情只包含公开商品信息与卖家公开资料，不包含联系方式、聊天记录或买家信息。
"""

_STOP_ERROR_CODES = frozenset(
    {"risk_cooldown", "risk_control", "not_logged_in", "session_expired"}
)


def _error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}


def _detail_profile(detail: ItemDetail, *, include_extra: bool, now: datetime) -> dict[str, Any]:
    item = detail.model_dump(mode="json")
    if not include_extra:
        item.pop("extra", None)
        seller = item.get("seller")
        if isinstance(seller, dict):
            seller.pop("extra", None)
    return {
        "item": item,
        "insights": summarize_item(detail, now=now).model_dump(mode="json"),
    }


async def _collect_details(
    service: XianyuService,
    item_ids: list[str],
) -> tuple[list[ItemDetail], list[dict[str, Any]], dict[str, Any] | None]:
    """去重并按顺序获取详情；在风控或登录失效时停止剩余请求。"""

    failures: list[dict[str, Any]] = []
    pending: list[str] = []
    seen: set[str] = set()
    for raw_id in item_ids:
        try:
            normalized = normalize_item_id(raw_id)
        except XianyuError as exc:
            failures.append(
                {
                    "item_id": str(raw_id),
                    "error": {"code": exc.code, "message": exc.message},
                }
            )
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        pending.append(normalized)

    details: list[ItemDetail] = []
    stopped: dict[str, Any] | None = None
    for index, item_id in enumerate(pending):
        try:
            detail = await service.get_detail(item_id)
        except XianyuError as exc:
            failures.append(
                {
                    "item_id": item_id,
                    "error": {"code": exc.code, "message": exc.message},
                }
            )
            if exc.code in _STOP_ERROR_CODES:
                stopped = {
                    "reason": exc.code,
                    "message": exc.message,
                    "item_id": item_id,
                    "remaining_ids": pending[index + 1 :],
                }
                break
            continue
        details.append(detail)
    return details, failures, stopped


def build_mcp_server(service: XianyuService | None = None):
    """构建 MCPServer；懒加载 SDK，避免仅使用 GUI 时受 MCP 版本影响。"""

    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确提示
        raise RuntimeError("当前环境缺少 MCP SDK 2.x，请运行 pip install -r requirements.txt") from exc

    service = service or XianyuService()
    server = MCPServer(
        name="xianyu-crawler",
        instructions=INSTRUCTIONS,
        version=__version__,
    )

    @server.tool(
        name="get_login_status",
        description="查看闲鱼登录会话是否就绪。不会返回 Cookie 或 token 明文。",
    )
    async def get_login_status() -> dict[str, Any]:
        session = service.store.status()
        payload: dict[str, Any] = {
            "ok": session.authenticated,
            "session": session.model_dump(mode="json"),
        }
        if not session.authenticated:
            payload["hint"] = (
                "请先启动 `python main.py gui`，在页面中点击“登录闲鱼”完成扫码，"
                "或导入自己的登录 Cookie；随后重试。"
            )
        return payload

    @server.tool(
        name="search_items",
        description=(
            "按关键词搜索闲鱼商品并返回结构化列表（标题、价格、所在地、标签、图片、商品链接）。"
            "sort 可选 default / newest / price_asc / price_desc / reduce；"
            "min_price 与 max_price 为可选的元价格区间；page 从 1 开始。"
            "响应附带 insights：本次返回样本的价格分布、地点/标签频次和数据范围提示，"
            "只代表返回样本，不代表平台整体行情。"
        ),
    )
    async def search_items(
        keyword: str,
        page: int = 1,
        page_size: int = 30,
        sort: str = "default",
        min_price: float | None = None,
        max_price: float | None = None,
    ) -> dict[str, Any]:
        try:
            query = SearchQuery(
                keyword=keyword,
                page=page,
                pages=1,
                page_size=page_size,
                sort=sort,  # type: ignore[arg-type]
                min_price=min_price,
                max_price=max_price,
            )
            if not service.store.is_authenticated:
                return _error(
                    "not_logged_in",
                    "尚未登录闲鱼。请先在 GUI 中登录，或导入有效的登录 Cookie。",
                )
            result = await service.search(query)
        except XianyuError as exc:
            return _error(exc.code, exc.message)
        except (ValidationError, ValueError) as exc:
            return _error("invalid_argument", _validation_message(exc))
        except Exception as exc:  # noqa: BLE001 - MCP 工具应返回可读错误
            logger.exception("search_items failed")
            return _error("internal_error", f"搜索失败：{type(exc).__name__}")

        payload = result.model_dump(mode="json")
        payload["insights"] = summarize_items(result.items).model_dump(mode="json")
        return {"ok": True, **payload}

    @server.tool(
        name="crawl_items",
        description=(
            "连续抓取多页闲鱼搜索结果并去重。pages 为 1-5；max_items 限制返回条数（默认 50，最大 150）。"
            "排序与价格筛选参数同 search_items。响应附带 insights，统计只针对截断后实际返回的商品。"
            "请保持默认节流，避免高频调用。"
        ),
    )
    async def crawl_items(
        keyword: str,
        pages: int = 3,
        page_size: int = 30,
        sort: str = "default",
        min_price: float | None = None,
        max_price: float | None = None,
        max_items: int = 50,
    ) -> dict[str, Any]:
        try:
            if max_items < 1 or max_items > 150:
                raise ValueError("max_items 必须在 1 到 150 之间")
            query = SearchQuery(
                keyword=keyword,
                page=1,
                pages=pages,
                page_size=page_size,
                sort=sort,  # type: ignore[arg-type]
                min_price=min_price,
                max_price=max_price,
            )
            if not service.store.is_authenticated:
                return _error(
                    "not_logged_in",
                    "尚未登录闲鱼。请先在 GUI 中登录，或导入有效的登录 Cookie。",
                )
            result = await service.search(query)
        except XianyuError as exc:
            return _error(exc.code, exc.message)
        except (ValidationError, ValueError) as exc:
            return _error("invalid_argument", _validation_message(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("crawl_items failed")
            return _error("internal_error", f"抓取失败：{type(exc).__name__}")

        payload = result.model_dump(mode="json")
        full_count = len(payload["items"])
        payload["items"] = payload["items"][:max_items]
        payload["returned"] = len(payload["items"])
        payload["truncated"] = full_count > len(payload["items"])
        payload["insights"] = summarize_items(
            result.items[:max_items],
            truncated=payload["truncated"],
        ).model_dump(mode="json")
        return {"ok": True, **payload}

    @server.tool(
        name="get_item_detail",
        description=(
            "获取单个闲鱼商品的公开详情。item_id 可以是数字商品 ID，也可以是商品链接"
            "（例如 https://www.goofish.com/item?id=...）。返回标题、价格、描述、全部图片、"
            "属性标签、浏览/想要/收藏数、发布时间、商品状态与卖家公开资料；"
            "未单独映射的公开字段放在 extra 中。不包含联系方式、聊天记录或买家信息。"
            "同时返回 insights：发布天数、相对页面原价的差额、描述/图片/属性数量和数据缺口提示。"
            "遇到 risk_cooldown 时不要在短时间内反复调用，请让用户在 GUI 详情弹层点击"
            "“在浏览器中验证”（会先自动处理滑块，失败时可手动完成），完成后再重试。"
        ),
    )
    async def get_item_detail(item_id: str) -> dict[str, Any]:
        try:
            if not service.store.is_authenticated:
                return _error(
                    "not_logged_in",
                    "尚未登录闲鱼。请先在 GUI 中登录，或导入有效的登录 Cookie。",
                )
            detail = await service.get_detail(item_id)
        except XianyuError as exc:
            return _error(exc.code, exc.message)
        except (ValidationError, ValueError) as exc:
            return _error("invalid_argument", _validation_message(exc))
        except Exception as exc:  # noqa: BLE001 - MCP 工具应返回可读错误
            logger.exception("get_item_detail failed")
            return _error("internal_error", f"获取商品详情失败：{type(exc).__name__}")

        profile = _detail_profile(
            detail,
            include_extra=True,
            now=datetime.now(timezone.utc),
        )
        return {"ok": True, **profile}

    @server.tool(
        name="get_item_details",
        description=(
            "一次获取最多 10 个闲鱼商品的公开详情（逐个请求并复用缓存）。item_ids 可传商品 ID 或链接，"
            "会自动去重；单个商品失败不会中断整批。默认省略原始 extra 字段，include_extra=true 可保留。"
            "返回成功商品的 item 与 insights、失败明细 failures，以及遇风控/登录失效时的 stopped。"
            "调用前先确认用户已登录；不要在同一批次外并发重复调用。"
        ),
    )
    async def get_item_details(
        item_ids: list[str],
        include_extra: bool = False,
    ) -> dict[str, Any]:
        try:
            if not item_ids:
                raise ValueError("item_ids 不能为空")
            if len(item_ids) > 10:
                raise ValueError("item_ids 最多包含 10 个商品")
            if not service.store.is_authenticated:
                return _error(
                    "not_logged_in",
                    "尚未登录闲鱼。请先在 GUI 中登录，或导入有效的登录 Cookie。",
                )
            details, failures, stopped = await _collect_details(service, item_ids)
        except XianyuError as exc:
            return _error(exc.code, exc.message)
        except (ValidationError, ValueError) as exc:
            return _error("invalid_argument", _validation_message(exc))
        except Exception as exc:  # noqa: BLE001 - MCP 工具应返回可读错误
            logger.exception("get_item_details failed")
            return _error("internal_error", f"批量获取商品详情失败：{type(exc).__name__}")

        now = datetime.now(timezone.utc)
        items = [
            _detail_profile(detail, include_extra=include_extra, now=now)
            for detail in details
        ]
        if not items:
            primary = failures[0]["error"] if failures else {
                "code": "invalid_argument",
                "message": "没有可获取的商品 ID。",
            }
            payload: dict[str, Any] = {
                "ok": False,
                "error": primary,
                "failures": failures,
                "stopped": stopped,
            }
            return payload
        return {
            "ok": True,
            "requested": len(item_ids),
            "returned": len(items),
            "items": items,
            "failures": failures,
            "stopped": stopped,
        }

    @server.tool(
        name="compare_items",
        description=(
            "对比 2-5 个闲鱼商品，逐个获取公开详情（复用缓存，遇风控立即停止）。返回每个商品的 item 与"
            " insights，以及 comparison：单值价格排名和价差、属性并集与共同/不同/部分缺失项、成色/运费/"
            "卖家等字段并排值和不可比提示 caveats。至少需要两个成功获取的详情；不给出购买建议或真伪结论。"
        ),
    )
    async def compare_items(item_ids: list[str]) -> dict[str, Any]:
        try:
            if len(item_ids) < 2:
                raise ValueError("至少需要两个商品 ID")
            if len(item_ids) > 5:
                raise ValueError("一次最多对比 5 个商品")
            if not service.store.is_authenticated:
                return _error(
                    "not_logged_in",
                    "尚未登录闲鱼。请先在 GUI 中登录，或导入有效的登录 Cookie。",
                )
            details, failures, stopped = await _collect_details(service, item_ids)
        except XianyuError as exc:
            return _error(exc.code, exc.message)
        except (ValidationError, ValueError) as exc:
            return _error("invalid_argument", _validation_message(exc))
        except Exception as exc:  # noqa: BLE001 - MCP 工具应返回可读错误
            logger.exception("compare_items failed")
            return _error("internal_error", f"对比商品失败：{type(exc).__name__}")

        if len(details) < 2:
            if not details and failures:
                error = failures[0]["error"]
            elif stopped is not None:
                error = next(
                    (
                        failure["error"]
                        for failure in failures
                        if failure["error"]["code"] == stopped["reason"]
                    ),
                    {"code": "insufficient_items", "message": "没有获取到两个不同的商品详情。"},
                )
            else:
                error = {
                    "code": "insufficient_items",
                    "message": "需要至少两个成功获取的不同商品详情才能对比。",
                }
            return {
                "ok": False,
                "error": error,
                "failures": failures,
                "stopped": stopped,
            }

        now = datetime.now(timezone.utc)
        comparison = compare_details(details)
        return {
            "ok": True,
            "items": [
                _detail_profile(detail, include_extra=False, now=now)
                for detail in details
            ],
            "comparison": comparison.model_dump(mode="json"),
            "failures": failures,
            "stopped": stopped,
        }

    return server


def run_mcp(
    transport: str = "stdio",
    *,
    host: str = "127.0.0.1",
    port: int = 8766,
) -> None:
    if transport not in {"stdio", "streamable-http"}:
        raise ValueError("MCP transport 仅支持 stdio 或 streamable-http")
    server = build_mcp_server()
    if transport == "stdio":
        server.run("stdio")
        return
    server.run("streamable-http", host=host, port=port, streamable_http_path="/mcp")


def _validation_message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ()))
        message = str(first.get("msg") or "参数不正确").removeprefix("Value error, ")
        return f"{location}：{message}" if location else message
    return str(exc) or "参数不正确"
