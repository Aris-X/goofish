"""本地 Web GUI 与 JSON API。"""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .auth import LoginManager
from .config import (
    AUTO_VERIFY_ENABLED,
    AUTO_VERIFY_MAX_ATTEMPTS,
    AUTO_VERIFY_WAIT_SECONDS,
    DATA_DIR,
    MCP_HTTP_HOST,
    MCP_HTTP_PORT,
    PROJECT_ROOT,
    VERIFY_HEADLESS,
    configure_browser_path,
)
from .exceptions import NotLoggedInError, XianyuError
from .models import (
    ImportCookieRequest,
    ItemDetail,
    LoginStartResponse,
    SearchQuery,
    SearchResult,
    VerifyStatus,
)
from .parser import parse_item_detail
from .service import XianyuService, normalize_item_id
from .session_store import SessionStore
from .verification import VerificationManager

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _session_payload(store: SessionStore, login_manager: LoginManager) -> dict[str, Any]:
    return {
        "session": store.status().model_dump(mode="json"),
        "login": login_manager.status.model_dump(mode="json"),
        "login_active": login_manager.is_running,
    }


def create_app(
    *,
    store: SessionStore | None = None,
    service: XianyuService | None = None,
    login_manager: LoginManager | None = None,
    verification_manager: VerificationManager | None = None,
) -> FastAPI:
    configure_browser_path()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    store = store or SessionStore()
    service = service or XianyuService(store)
    login_manager = login_manager or LoginManager(store)
    if verification_manager is None:
        verification_manager = VerificationManager(
            store,
            on_success=getattr(service, "clear_detail_cooldown", None),
            headless=VERIFY_HEADLESS,
            auto_verify=AUTO_VERIFY_ENABLED,
            max_attempts=AUTO_VERIFY_MAX_ATTEMPTS,
            auto_wait_seconds=AUTO_VERIFY_WAIT_SECONDS,
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await app.state.verification_manager.shutdown()
        await app.state.login_manager.shutdown()
        await app.state.service.aclose()

    app = FastAPI(
        title="闲鱼商品搜索爬虫",
        description="本地 GUI 与 JSON API。凭据只保存在本机 data/session.json。",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.store = store
    app.state.service = service
    app.state.login_manager = login_manager
    app.state.verification_manager = verification_manager

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(XianyuError)
    async def xianyu_error_handler(_: Request, exc: XianyuError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.to_dict()},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, exc: RequestValidationError):
        errors = exc.errors()
        message = "请求参数不正确"
        if errors:
            error = errors[0]
            raw_message = str(error.get("msg") or "").removeprefix("Value error, ")
            location = ".".join(str(part) for part in error.get("loc", ()) if part != "body")
            message = f"{location}：{raw_message}" if location else raw_message
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_error", "message": message}},
        )

    @app.get("/", include_in_schema=False)
    async def index():
        index_file = STATIC_DIR / "index.html"
        if not index_file.is_file():
            return JSONResponse(
                status_code=503,
                content={"error": {"code": "ui_missing", "message": "GUI 静态文件缺失"}},
            )
        return FileResponse(index_file, headers={"Cache-Control": "no-cache"})

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        icon = STATIC_DIR / "favicon.svg"
        if icon.is_file():
            return FileResponse(icon, media_type="image/svg+xml")
        return JSONResponse(status_code=204, content={})

    @app.get("/api/health", include_in_schema=False)
    async def health():
        return {"status": "ok"}

    @app.get("/api/meta", include_in_schema=False)
    async def meta() -> dict[str, Any]:
        """帮助 GUI 生成可直接粘贴的 MCP 客户端配置；不含任何凭据。"""

        command = [sys.executable, str(PROJECT_ROOT / "main.py"), "mcp"]
        return {
            "version": __version__,
            "project_root": str(PROJECT_ROOT),
            "python": sys.executable,
            "mcp_command": command,
            "mcp_config": {
                "mcpServers": {
                    "xianyu-crawler": {
                        "command": command[0],
                        "args": command[1:],
                        "cwd": str(PROJECT_ROOT),
                    }
                }
            },
            "mcp_http_url": f"http://{MCP_HTTP_HOST}:{MCP_HTTP_PORT}/mcp",
        }

    @app.get("/api/status")
    async def status() -> dict[str, Any]:
        return _session_payload(store, login_manager)

    @app.post("/api/auth/login", response_model=LoginStartResponse)
    async def start_login() -> LoginStartResponse:
        if verification_manager.is_running:
            raise XianyuError(
                "浏览器验证窗口正在使用中，请先完成或取消验证。",
                code="browser_busy",
                status_code=409,
            )
        login_status = await login_manager.start()
        return LoginStartResponse(status=login_status)

    @app.post("/api/auth/cancel")
    async def cancel_login() -> dict[str, Any]:
        await login_manager.cancel()
        return _session_payload(store, login_manager)

    @app.post("/api/auth/logout")
    async def logout() -> dict[str, Any]:
        if verification_manager.is_running:
            raise XianyuError(
                "浏览器验证窗口正在使用中，请先完成或取消验证。",
                code="browser_busy",
                status_code=409,
            )
        await login_manager.cancel()
        store.clear()
        try:
            login_manager.reset("已清除本地登录会话。")
        except RuntimeError:
            pass
        return _session_payload(store, login_manager)

    @app.post("/api/auth/import")
    async def import_cookie(payload: ImportCookieRequest) -> dict[str, Any]:
        if login_manager.is_running:
            raise XianyuError(
                "浏览器登录流程正在进行，请先取消后再导入 Cookie。",
                code="login_in_progress",
                status_code=409,
            )
        if verification_manager.is_running:
            raise XianyuError(
                "浏览器验证窗口正在使用中，请先完成或取消验证。",
                code="browser_busy",
                status_code=409,
            )
        try:
            store.import_cookie_text(payload.text)
        except ValueError as exc:
            raise XianyuError(str(exc), code="invalid_cookie", status_code=400) from exc
        login_manager.reset("Cookie 已导入，可以开始搜索。")
        return _session_payload(store, login_manager)

    @app.post("/api/search", response_model=SearchResult)
    async def search(query: SearchQuery) -> SearchResult:
        return await service.search(query)

    @app.get("/api/items/{item_id}", response_model=ItemDetail)
    async def item_detail(item_id: str) -> ItemDetail:
        normalized = normalize_item_id(item_id)
        if not store.is_authenticated:
            raise NotLoggedInError("尚未登录闲鱼，请先在 GUI 中登录或导入有效 Cookie。")
        captured = verification_manager.take_captured_payload(normalized)
        if captured is not None:
            try:
                detail = parse_item_detail(captured, item_id=normalized)
            except ValueError:
                logger.warning("验证窗口中捕获的详情响应无法解析", exc_info=True)
            else:
                cache_detail = getattr(service, "cache_detail", None)
                if cache_detail is not None:
                    cache_detail(detail)
                return detail
        return await service.get_detail(normalized)

    @app.post("/api/items/{item_id}/verify", response_model=VerifyStatus)
    async def verify_item(item_id: str) -> VerifyStatus:
        if login_manager.is_running:
            raise XianyuError(
                "浏览器登录窗口正在使用中，请先完成或取消登录。",
                code="browser_busy",
                status_code=409,
            )
        if not store.is_authenticated:
            raise NotLoggedInError("尚未登录闲鱼，请先在 GUI 中登录后再进行人机验证。")
        normalized = normalize_item_id(item_id)
        return await verification_manager.start(normalized)

    @app.get("/api/verify/status", response_model=VerifyStatus)
    async def verify_status() -> VerifyStatus:
        return verification_manager.status

    @app.post("/api/verify/finish", response_model=VerifyStatus)
    async def verify_finish() -> VerifyStatus:
        return await verification_manager.finish()

    @app.post("/api/verify/cancel", response_model=VerifyStatus)
    async def verify_cancel() -> VerifyStatus:
        return await verification_manager.cancel()

    return app


# uvicorn xianyu_crawler.web:app 也可用
app = create_app()
