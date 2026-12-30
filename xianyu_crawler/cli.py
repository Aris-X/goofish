"""命令行入口：默认启动 GUI，也可运行 MCP 或命令行搜索。"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import threading
import webbrowser

from . import __version__
from .config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    MCP_HTTP_HOST,
    MCP_HTTP_PORT,
    configure_browser_path,
)
from .exceptions import XianyuError
from .models import SearchQuery
from .parser import SORT_KEYS
from .service import XianyuService
from .session_store import SessionStore

logger = logging.getLogger("xianyu_crawler")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xianyu-crawler",
        description="闲鱼商品搜索爬虫：浏览器登录、Web GUI、MCP 服务",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    gui = sub.add_parser("gui", help="启动本地 Web GUI（默认命令）")
    gui.add_argument("--host", default=DEFAULT_HOST, help=f"监听地址，默认 {DEFAULT_HOST}")
    gui.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"监听端口，默认 {DEFAULT_PORT}")
    gui.add_argument("--no-browser", action="store_true", help="启动后不自动打开系统浏览器")

    mcp = sub.add_parser("mcp", help="启动 MCP 服务")
    mcp.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="stdio 供 MCP 客户端拉起；streamable-http 提供本地 HTTP 端点",
    )
    mcp.add_argument("--host", default=MCP_HTTP_HOST, help=f"HTTP 监听地址，默认 {MCP_HTTP_HOST}")
    mcp.add_argument(
        "--port",
        type=int,
        default=MCP_HTTP_PORT,
        help=f"HTTP 端口，默认 {MCP_HTTP_PORT}",
    )

    login = sub.add_parser("login", help="不启动 GUI，直接弹出浏览器完成登录")
    login.add_argument("--timeout", type=float, default=None, help="等待登录的秒数")

    search = sub.add_parser("search", help="在终端执行一次搜索（需要已登录）")
    search.add_argument("keyword", help="搜索关键词")
    search.add_argument("--page", type=int, default=1, help="起始页，默认 1")
    search.add_argument("--pages", type=int, default=1, help="连续抓取页数，默认 1")
    search.add_argument("--page-size", type=int, default=30, help="每页条数（1-30）")
    search.add_argument("--sort", choices=SORT_KEYS, default="default", help="排序方式")
    search.add_argument("--min-price", type=float, default=None, help="最低价（元）")
    search.add_argument("--max-price", type=float, default=None, help="最高价（元）")
    search.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")

    detail = sub.add_parser("detail", help="查看单个商品的公开详情（需要已登录）")
    detail.add_argument("item", help="商品 ID，或 https://www.goofish.com/item?id=... 链接")
    detail.add_argument("--json", action="store_true", dest="as_json", help="输出完整 JSON")

    status = sub.add_parser("status", help="查看登录会话状态（不输出凭据）")
    status.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")

    return parser


def main(argv: list[str] | None = None) -> None:
    configure_browser_path()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    parser = build_parser()
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if not raw_args:
        # 不带子命令时等同于 `python main.py gui`，argparse 才会填充默认参数。
        raw_args = ["gui"]
    args = parser.parse_args(raw_args)
    command = args.command
    if command is None:  # pragma: no cover - 仅在解析了无子命令的 --help 时出现
        parser.print_help()
        return

    if command == "gui":
        _run_gui(args)
    elif command == "mcp":
        _run_mcp(args)
    elif command == "login":
        _run_login(args)
    elif command == "search":
        raise SystemExit(_run_search(args))
    elif command == "detail":
        raise SystemExit(_run_detail(args))
    elif command == "status":
        _run_status(args)
    else:  # pragma: no cover
        parser.print_help()


def _run_gui(args: argparse.Namespace) -> None:
    import uvicorn

    from .web import create_app

    host = args.host
    port = args.port
    app = create_app()
    display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    url = f"http://{display_host}:{port}"
    print(f"GUI 已启动：{url}  （按 Ctrl+C 退出）", file=sys.stderr, flush=True)
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="info")


def _run_mcp(args: argparse.Namespace) -> None:
    from .mcp_server import run_mcp

    if args.transport == "streamable-http":
        print(
            f"MCP HTTP 端点：http://{args.host}:{args.port}/mcp",
            file=sys.stderr,
            flush=True,
        )
    run_mcp(args.transport, host=args.host, port=args.port)


def _run_login(args: argparse.Namespace) -> None:
    store = SessionStore()
    from .auth import LoginManager

    async def run() -> int:
        manager = LoginManager(store)
        if args.timeout is not None:
            manager.timeout = args.timeout
        await manager.start()
        last_state = None
        try:
            while True:
                status = manager.status
                if status.state != last_state:
                    print(status.message, file=sys.stderr, flush=True)
                    last_state = status.state
                if status.state in {"success", "error", "cancelled"}:
                    break
                await asyncio.sleep(0.5)
        except (KeyboardInterrupt, asyncio.CancelledError):
            await manager.cancel()
        final = manager.status
        print(
            json.dumps(final.model_dump(mode="json"), ensure_ascii=False),
            file=sys.stderr,
        )
        return 0 if final.state == "success" else 1

    try:
        code = asyncio.run(run())
    except KeyboardInterrupt:
        code = 130
    raise SystemExit(code)


def _run_search(args: argparse.Namespace) -> int:
    store = SessionStore()
    service = XianyuService(store)

    async def run():
        query = SearchQuery(
            keyword=args.keyword,
            page=args.page,
            pages=args.pages,
            page_size=args.page_size,
            sort=args.sort,
            min_price=args.min_price,
            max_price=args.max_price,
        )
        try:
            return await service.search(query)
        finally:
            await service.aclose()

    try:
        result = asyncio.run(run())
    except XianyuError as exc:
        print(f"搜索失败：{exc.message}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        print(f"关键词：{result.keyword}  共 {result.total if result.total is not None else '?'} 条")
        for index, item in enumerate(result.items, start=1):
            price = item.price_text or (f"¥{item.price}" if item.price is not None else "价格未知")
            location = f" · {item.location}" if item.location else ""
            print(f"{index:>3}. {item.title}\n     {price}{location}  {item.url}")
        if result.has_more:
            print("……还有更多结果，可增加 --pages 或调整 --page。")
    return 0


def _run_status(args: argparse.Namespace) -> int:
    session = SessionStore().status()
    if args.as_json:
        print(json.dumps(session.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        print(f"登录状态：{'已登录' if session.authenticated else '未登录'}")
        print(f"用户 ID：{session.user_id or '—'}")
        print(f"令牌：{session.token_masked or '—'}")
        print(f"会话更新时间：{session.updated_at.isoformat() if session.updated_at else '—'}")
    return 0


def _run_detail(args: argparse.Namespace) -> int:
    store = SessionStore()
    service = XianyuService(store)

    async def run():
        try:
            return await service.get_detail(args.item)
        finally:
            await service.aclose()

    try:
        detail = asyncio.run(run())
    except XianyuError as exc:
        print(f"获取详情失败：{exc.message}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(detail.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0

    print(detail.title)
    print(f"商品 ID：{detail.id}")
    print(f"价格：{detail.price_text or '—'}")
    if detail.original_price is not None:
        print(f"原价：¥{detail.original_price:g}")
    if detail.status_text or detail.status:
        print(f"状态：{detail.status_text or detail.status}")
    if detail.condition:
        print(f"成色：{detail.condition}")
    if detail.location:
        print(f"地区：{detail.location}")
    if detail.shipping:
        print(f"运费：{detail.shipping}")
    if detail.category_id:
        print(f"分类 ID：{detail.category_id}")
    if detail.sold_count is not None:
        print(f"已售：{detail.sold_count}")
    if detail.quantity is not None:
        print(f"库存：{detail.quantity}")
    stats = []
    if detail.browse_count is not None:
        stats.append(f"浏览 {detail.browse_count}")
    if detail.want_count is not None:
        stats.append(f"想要 {detail.want_count}")
    if detail.collect_count is not None:
        stats.append(f"收藏 {detail.collect_count}")
    if stats:
        print("热度：" + " · ".join(stats))
    if detail.tags:
        print("标签：" + " / ".join(detail.tags))
    for attribute in detail.attributes:
        print(f"{attribute.name}：{attribute.value}")
    if detail.appraisal_title:
        print(f"验货服务：{detail.appraisal_title}")
    if detail.seller.nick or detail.seller.id:
        print(
            "卖家：" + (detail.seller.nick or "—") + (f"（{detail.seller.id}）" if detail.seller.id else "")
        )
    seller_bits = []
    if detail.seller.publish_city:
        seller_bits.append(detail.seller.publish_city)
    if detail.seller.registered_days is not None:
        seller_bits.append(f"注册 {detail.seller.registered_days} 天")
    if detail.seller.sold_count is not None:
        seller_bits.append(f"卖出 {detail.seller.sold_count} 件")
    if detail.seller.good_rate:
        seller_bits.append(f"好评率 {detail.seller.good_rate}")
    if seller_bits:
        print("卖家资料：" + " · ".join(seller_bits))
    if detail.seller.badges:
        badge_texts = [badge.text for badge in detail.seller.badges if badge.text]
        if badge_texts:
            print("卖家标签：" + " / ".join(badge_texts))
    print(f"图片：{len(detail.images)} 张")
    if detail.video_url:
        print(f"视频：{detail.video_url}")
    if detail.description:
        print("\n描述：\n" + detail.description)
    print(f"\n链接：{detail.url}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    main()
