"""商品详情的人机验证流程：优先自动处理滑块，失败时保留人工兜底。"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from typing import Any

from .captcha import CaptchaSolveResult, SliderCaptchaSolver
from .config import (
    AUTO_VERIFY_ENABLED,
    AUTO_VERIFY_MAX_ATTEMPTS,
    AUTO_VERIFY_WAIT_SECONDS,
    DATA_DIR,
    VERIFY_HEADLESS,
    VERIFY_TIMEOUT_SECONDS,
    chromium_launch_args,
    configure_browser_path,
)
from .exceptions import NotLoggedInError
from .models import VerifyStatus
from .parser import ITEM_URL
from .session_store import SessionStore

logger = logging.getLogger(__name__)
DETAIL_API_PATH = "/mtop.taobao.idle.pc.detail/"


def detail_response_succeeded(payload: Any, item_id: str) -> bool:
    """判断详情接口响应是否为当前商品的成功响应。"""

    if not isinstance(payload, dict):
        return False
    ret = payload.get("ret")
    if isinstance(ret, str):
        rets = [ret]
    elif isinstance(ret, list):
        rets = [str(entry) for entry in ret]
    else:
        return False
    if not rets or not all("SUCCESS" in entry.upper() and "FAIL" not in entry.upper() for entry in rets):
        return False

    data = payload.get("data")
    if not isinstance(data, dict):
        return False
    nested = data.get("itemDetailDO")
    if isinstance(nested, dict):
        data = nested
    item = data.get("itemDO")
    if not isinstance(item, dict):
        return False

    payload_item_id = str(item.get("itemId") or "").strip()
    return not payload_item_id or payload_item_id == str(item_id)


def _friendly_error(exc: BaseException) -> str:
    text = str(exc)
    lowered = text.lower()
    if "executable doesn't exist" in lowered or "playwright install" in lowered:
        return "未找到 Chromium 浏览器。请在项目环境中运行 `python -m playwright install chromium` 后重试。"
    if (
        "missing x server" in lowered
        or "no display" in lowered
        or "$display" in lowered
        or "target page, context or browser has been closed" in lowered
    ):
        return (
            "无法启动有界面浏览器。请确认本机有桌面环境并可正常显示窗口；"
            "服务器/无桌面环境可使用“导入 Cookie”方式。"
        )
    detail = " ".join(text.split())
    if len(detail) > 220:
        detail = detail[:220] + "…"
    return f"浏览器验证失败：{detail}" if detail else "浏览器验证失败。"


class VerificationManager:
    """管理一次带当前会话的可见浏览器验证窗口。

    打开官方商品页后，默认先尝试自动拖动阿里 ``nc`` 滑块；遇到拼图/点选
    等无法自动处理的验证、自动重试失败或超时前，用户仍可在浏览器窗口中
    手动完成。检测到详情接口成功响应后保存 Cookie，并允许详情请求立即重试。
    """

    def __init__(
        self,
        store: SessionStore,
        *,
        timeout: float = VERIFY_TIMEOUT_SECONDS,
        on_success: Callable[[], None] | None = None,
        headless: bool = VERIFY_HEADLESS,
        item_url_template: str = ITEM_URL,
        auto_verify: bool | None = None,
        max_attempts: int = AUTO_VERIFY_MAX_ATTEMPTS,
        auto_wait_seconds: float = AUTO_VERIFY_WAIT_SECONDS,
        solver: SliderCaptchaSolver | None = None,
    ) -> None:
        self.store = store
        self.timeout = timeout
        self.on_success = on_success
        self.headless = headless
        self.item_url_template = item_url_template
        self.auto_verify = AUTO_VERIFY_ENABLED if auto_verify is None else bool(auto_verify)
        self.max_attempts = max(1, int(max_attempts))
        self.auto_wait_seconds = max(1.0, float(auto_wait_seconds))
        self.solver = solver or SliderCaptchaSolver(max_attempts=self.max_attempts)
        self._status = VerifyStatus()
        self._task: asyncio.Task[None] | None = None
        self._auto_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._manual_finish = False
        self._pending_payload: dict[str, Any] | None = None
        self._captured_payloads: dict[str, dict[str, Any]] = {}
        self._run_token = 0

    @property
    def status(self) -> VerifyStatus:
        return self._status.model_copy(deep=True)

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def take_captured_payload(self, item_id: str) -> dict[str, Any] | None:
        """取走验证窗口中捕获到的成功详情响应（仅取一次）。"""

        return self._captured_payloads.pop(item_id, None)

    async def start(self, item_id: str) -> VerifyStatus:
        async with self._lock:
            if self.is_running:
                return self.status
            if not self.store.is_authenticated:
                raise NotLoggedInError("尚未登录闲鱼，请先在 GUI 中登录后再进行人机验证。")
            self._run_token += 1
            token = self._run_token
            self._manual_finish = False
            self._pending_payload = None
            self._wake = asyncio.Event()
            self._captured_payloads.clear()
            self._status = VerifyStatus(
                state="launching",
                message="正在打开验证浏览器…",
                browser_open=False,
                item_id=item_id,
                auto_verify=self.auto_verify,
                auto_state="watching" if self.auto_verify else "disabled",
            )
            self._task = asyncio.create_task(
                self._flow(item_id, token),
                name="xianyu-browser-verification",
            )
            return self.status

    async def finish(self) -> VerifyStatus:
        """用户确认已完成验证，保存当前浏览器会话。"""

        async with self._lock:
            if self.is_running and self._status.state == "waiting":
                self._manual_finish = True
                self._status = self._status.model_copy(update={"message": "正在保存验证会话…"})
                self._wake.set()
            return self.status

    async def cancel(self) -> VerifyStatus:
        task: asyncio.Task[None] | None = None
        async with self._lock:
            if self.is_running and self._status.state in {"launching", "waiting"}:
                task = self._task
                self._status = VerifyStatus(
                    state="cancelled",
                    message="已取消浏览器验证。",
                    browser_open=False,
                    item_id=self._status.item_id,
                    auto_verify=self.auto_verify,
                    auto_state=self._status.auto_state,
                    attempts=self._status.attempts,
                )
                self._wake.set()
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("取消浏览器验证时发生异常")
        return self.status

    async def shutdown(self) -> None:
        task = self._task
        if task is None or task.done():
            return
        async with self._lock:
            self._status = VerifyStatus(
                state="cancelled",
                message="已关闭验证窗口。",
                browser_open=False,
                item_id=self._status.item_id,
                auto_verify=self.auto_verify,
                auto_state=self._status.auto_state,
                attempts=self._status.attempts,
            )
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("关闭验证窗口时发生异常")

    async def _flow(self, item_id: str, token: int) -> None:
        browser = None
        try:
            configure_browser_path()
            from playwright.async_api import async_playwright

            browser_env = os.environ.copy()
            browser_env["XDG_CONFIG_HOME"] = str(DATA_DIR / "browser" / "config")
            browser_env["XDG_CACHE_HOME"] = str(DATA_DIR / "browser" / "cache")
            (DATA_DIR / "browser" / "config").mkdir(parents=True, exist_ok=True)
            (DATA_DIR / "browser" / "cache").mkdir(parents=True, exist_ok=True)

            self._status = VerifyStatus(
                state="launching",
                message="正在打开验证浏览器…",
                browser_open=False,
                item_id=item_id,
                auto_verify=self.auto_verify,
                auto_state="watching" if self.auto_verify else "disabled",
            )

            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(
                    headless=self.headless,
                    args=chromium_launch_args(),
                    env=browser_env,
                )
                context = await browser.new_context(
                    storage_state=self.store.storage_state(),
                    locale="zh-CN",
                    timezone_id="Asia/Shanghai",
                    viewport={"width": 1280, "height": 860},
                )
                self._status = VerifyStatus(
                    state="waiting",
                    message=(
                        (
                            "正在检测并自动完成闲鱼的人机校验；如自动验证失败，"
                            "请在弹出的浏览器窗口中手动完成，再回到这里点击“我已完成验证”。"
                        )
                        if self.auto_verify
                        else (
                            "请在弹出的浏览器窗口中完成闲鱼的人机校验。完成后回到这里点击"
                            "“我已完成验证”；如果页面自动加载出商品，也会自动继续。"
                        )
                    ),
                    browser_open=True,
                    item_id=item_id,
                    auto_verify=self.auto_verify,
                    auto_state="watching" if self.auto_verify else "disabled",
                )

                attached: set[int] = set()

                def attach_page(page_obj: Any) -> None:
                    if id(page_obj) in attached:
                        return
                    attached.add(id(page_obj))
                    page_obj.on(
                        "response",
                        lambda response: asyncio.create_task(
                            self._capture_response(response, item_id, token)
                        ),
                    )

                context.on("page", attach_page)
                page = await context.new_page()
                attach_page(page)

                try:
                    await page.goto(
                        self.item_url_template.format(item_id=item_id),
                        wait_until="domcontentloaded",
                        timeout=60_000,
                    )
                    await page.bring_to_front()
                except Exception:
                    logger.warning("打开验证页面失败，继续等待用户操作", exc_info=True)

                if self.auto_verify:
                    self._auto_task = asyncio.create_task(
                        self._auto_solve(page, item_id, token),
                        name="xianyu-captcha-solver",
                    )

                deadline = time.monotonic() + max(1.0, float(self.timeout))
                while True:
                    if self._manual_finish or self._pending_payload is not None:
                        break
                    if not browser.is_connected():
                        self._status = VerifyStatus(
                            state="cancelled",
                            message="验证窗口已关闭，未完成验证。",
                            browser_open=False,
                            item_id=item_id,
                            auto_verify=self.auto_verify,
                            auto_state=self._status.auto_state,
                            attempts=self._status.attempts,
                        )
                        return
                    if time.monotonic() >= deadline:
                        self._status = VerifyStatus(
                            state="error",
                            message="等待人机验证超时，请重试。",
                            browser_open=False,
                            item_id=item_id,
                            auto_verify=self.auto_verify,
                            auto_state=self._status.auto_state,
                            attempts=self._status.attempts,
                        )
                        return
                    try:
                        await asyncio.wait_for(self._wake.wait(), timeout=0.5)
                    except asyncio.TimeoutError:
                        pass

                await self._stop_auto_task()
                state = await context.storage_state()
                user_agent = None
                try:
                    value = await page.evaluate("() => navigator.userAgent")
                    if isinstance(value, str):
                        user_agent = value
                except Exception:
                    logger.debug("读取验证浏览器 User-Agent 失败", exc_info=True)
                self.store.save_storage_state(
                    state,
                    source="browser_verification",
                    user_agent=user_agent,
                )

                payload = self._pending_payload
                if payload is not None:
                    self._captured_payloads[item_id] = payload
                callback = self.on_success
                if callback is not None:
                    try:
                        callback()
                    except Exception:
                        logger.exception("验证成功后的回调执行失败")
                self._status = VerifyStatus(
                    state="success",
                    message="验证完成，已保存最新会话。",
                    browser_open=False,
                    item_id=item_id,
                    auto_verify=self.auto_verify,
                    auto_state=self._status.auto_state,
                    attempts=self._status.attempts,
                )
        except asyncio.CancelledError:
            self._status = VerifyStatus(
                state="cancelled",
                message="已取消浏览器验证。",
                browser_open=False,
                item_id=item_id,
                auto_verify=self.auto_verify,
                auto_state=self._status.auto_state,
                attempts=self._status.attempts,
            )
            raise
        except Exception as exc:  # noqa: BLE001 - 需要把启动/浏览器错误反馈给界面
            logger.exception("浏览器验证失败")
            self._status = VerifyStatus(
                state="error",
                message=_friendly_error(exc),
                browser_open=False,
                item_id=item_id,
                auto_verify=self.auto_verify,
                auto_state="failed" if self.auto_verify else "disabled",
                attempts=self._status.attempts,
            )
        finally:
            await self._stop_auto_task()
            if browser is not None:
                try:
                    await browser.close()
                except Exception:
                    logger.debug("关闭验证浏览器时发生异常", exc_info=True)
            if self._status.state in {"launching", "waiting"}:
                self._status = self._status.model_copy(update={"browser_open": False})

    async def _auto_solve(self, page: Any, item_id: str, token: int) -> None:
        """在等待验证期间自动处理可识别的滑块。"""

        def should_stop() -> bool:
            return (
                token != self._run_token
                or self._status.state != "waiting"
                or self._manual_finish
                or self._pending_payload is not None
            )

        def is_complete() -> bool:
            return self._pending_payload is not None

        def publish(message: str, auto_state: str, attempts: int) -> None:
            if token != self._run_token or self._status.state != "waiting":
                return
            if self._manual_finish or self._pending_payload is not None:
                return
            self._status = self._status.model_copy(
                update={
                    "message": message,
                    "auto_state": auto_state,
                    "attempts": attempts,
                }
            )

        def on_progress(message: str, attempts: int) -> None:
            publish(message, "solving", attempts)

        try:
            result: CaptchaSolveResult = await self.solver.solve(
                page,
                should_stop=should_stop,
                is_complete=is_complete,
                on_progress=on_progress,
                timeout=self.auto_wait_seconds,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 自动验证失败必须退回人工，而不是中断页面
            logger.exception("自动验证任务异常")
            publish(
                "自动验证出现异常，请在浏览器窗口中手动完成，再点击“我已完成验证”。",
                "failed",
                self._status.attempts,
            )
            return

        if result.state == "stopped" or should_stop():
            return
        if result.state == "solved":
            publish("自动验证已提交，正在等待商品页面加载…", "solved", result.attempts)
            return

        auto_state = "unsupported" if result.state == "unsupported" else "failed"
        reason = result.message or "自动验证未通过。"
        publish(
            f"{reason} 请在浏览器窗口中手动完成，再点击“我已完成验证”。",
            auto_state,
            result.attempts,
        )

    async def _stop_auto_task(self) -> None:
        task = self._auto_task
        self._auto_task = None
        if task is None:
            return
        if not task.done():
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.debug("自动验证任务结束时发生异常", exc_info=True)

    async def _capture_response(
        self,
        response: Any,
        item_id: str,
        token: int,
    ) -> None:
        if token != self._run_token or self._pending_payload is not None:
            return
        if DETAIL_API_PATH not in response.url:
            return
        try:
            payload = await response.json()
        except Exception:
            return
        if token != self._run_token or self._pending_payload is not None:
            return
        if not detail_response_succeeded(payload, item_id):
            return
        self._pending_payload = payload
        self._wake.set()
