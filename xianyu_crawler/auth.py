"""使用 Playwright 打开真实浏览器，由用户本人完成闲鱼登录并保存会话。"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

from .config import (
    DATA_DIR,
    LOGIN_TIMEOUT_SECONDS,
    chromium_launch_args,
    configure_browser_path,
)
from .models import LoginStatus
from .session_store import SessionStore

logger = logging.getLogger(__name__)
LOGIN_URL = "https://www.goofish.com/login?redirectURL=https%3A%2F%2Fwww.goofish.com%2F"


def _cookie_map(cookies: list[dict[str, Any]]) -> dict[str, str]:
    return {
        str(cookie.get("name")): str(cookie.get("value") or "")
        for cookie in cookies
        if cookie.get("name") and cookie.get("value")
    }


def has_login_cookie(cookies: list[dict[str, Any]]) -> bool:
    """``unb`` 在成功登录后才出现；访客也会有 cookie2 和 _m_h5_tk。"""

    values = _cookie_map(cookies)
    return bool(values.get("unb")) and bool(values.get("cookie2") or values.get("_m_h5_tk"))


class LoginManager:
    """管理有界面浏览器中的扫码/短信登录流程。

    浏览器只负责让用户本人完成官方登录页面；程序不注入验证码答案，也不隐藏
    自动化特征。登录成功后保存浏览器生成的 Cookie 与 storage state。
    """

    def __init__(
        self,
        store: SessionStore,
        *,
        timeout: float = LOGIN_TIMEOUT_SECONDS,
    ) -> None:
        self.store = store
        self.timeout = timeout
        self._status = LoginStatus()
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    @property
    def status(self) -> LoginStatus:
        return self._status.model_copy(deep=True)

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> LoginStatus:
        async with self._lock:
            if self.is_running:
                return self.status
            self._status = LoginStatus(
                state="launching",
                message="正在启动浏览器并打开闲鱼登录页…",
                browser_open=False,
            )
            self._task = asyncio.create_task(self._login_flow(), name="xianyu-browser-login")
            return self.status

    async def cancel(self) -> LoginStatus:
        task: asyncio.Task[None] | None = None
        async with self._lock:
            if self.is_running:
                task = self._task
                self._status = LoginStatus(
                    state="cancelled",
                    message="已取消登录。",
                    browser_open=False,
                )
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("取消登录任务时发生异常")
        elif self._status.state in {"idle", "waiting", "launching"}:
            self._status = LoginStatus(
                state="cancelled",
                message="已取消登录。",
                browser_open=False,
            )
        return self.status

    async def shutdown(self) -> None:
        if self.is_running:
            await self.cancel()

    def reset(self, message: str = "") -> None:
        """仅供 Web 层在导入/清除会话后重置登录提示。"""

        if self.is_running:
            raise RuntimeError("登录流程仍在运行")
        self._status = LoginStatus(state="idle", message=message, browser_open=False)

    async def _login_flow(self) -> None:
        browser = None
        try:
            configure_browser_path()
            from playwright.async_api import async_playwright

            browser_env = os.environ.copy()
            # 某些环境的主目录/XDG 目录只读。把浏览器配置与缓存放进数据目录，
            # 既避免启动失败，也避免污染用户日常浏览器配置。
            browser_env["XDG_CONFIG_HOME"] = str(DATA_DIR / "browser" / "config")
            browser_env["XDG_CACHE_HOME"] = str(DATA_DIR / "browser" / "cache")
            (DATA_DIR / "browser" / "config").mkdir(parents=True, exist_ok=True)
            (DATA_DIR / "browser" / "cache").mkdir(parents=True, exist_ok=True)

            async with async_playwright() as playwright:
                self._status = LoginStatus(
                    state="launching",
                    message="正在启动浏览器并打开闲鱼登录页…",
                    browser_open=False,
                )
                browser = await playwright.chromium.launch(
                    headless=False,
                    args=chromium_launch_args(),
                    env=browser_env,
                )
                context = await browser.new_context(
                    locale="zh-CN",
                    timezone_id="Asia/Shanghai",
                    viewport={"width": 1280, "height": 860},
                )
                page = await context.new_page()
                await page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
                try:
                    await page.bring_to_front()
                except Exception:
                    logger.debug("无法将登录窗口置于前台", exc_info=True)

                self._status = LoginStatus(
                    state="waiting",
                    message=(
                        "请在弹出的浏览器窗口中用闲鱼 App 扫码，或按页面提示完成登录。"
                        "登录期间请不要关闭该窗口。"
                    ),
                    browser_open=True,
                )
                await self._wait_for_login(context, page)
                return
        except asyncio.CancelledError:
            self._status = LoginStatus(
                state="cancelled",
                message="已取消登录。",
                browser_open=False,
            )
            raise
        except Exception as exc:  # noqa: BLE001 - 需要把启动失败原因反馈给界面
            self._status = LoginStatus(
                state="error",
                message=_friendly_error(exc),
                browser_open=False,
            )
        finally:
            if browser is not None:
                try:
                    await browser.close()
                except Exception:
                    logger.debug("关闭登录浏览器时发生异常", exc_info=True)
            if self._status.state in {"launching", "waiting"}:
                self._status = self._status.model_copy(update={"browser_open": False})

    async def _wait_for_login(self, context: Any, page: Any) -> None:
        deadline = time.monotonic() + max(30.0, self.timeout)
        while True:
            if page.is_closed():
                self._status = LoginStatus(
                    state="error",
                    message="登录窗口已关闭，登录未完成。请重新点击登录。",
                    browser_open=False,
                )
                return
            cookies = await context.cookies()
            if has_login_cookie(cookies):
                # 等待登录后的跳转与剩余 Cookie 落地。
                await asyncio.sleep(1.5)
                cookies = await context.cookies()
                if not has_login_cookie(cookies):
                    continue
                state = await context.storage_state()
                try:
                    user_agent = await page.evaluate("() => navigator.userAgent")
                except Exception:
                    logger.debug("读取浏览器 User-Agent 失败", exc_info=True)
                    user_agent = None
                self.store.save_storage_state(
                    state,
                    source="browser_login",
                    user_agent=user_agent if isinstance(user_agent, str) else None,
                )
                self._status = LoginStatus(
                    state="success",
                    message="登录成功，会话已保存，可以开始搜索了。",
                    browser_open=False,
                )
                return

            if time.monotonic() >= deadline:
                self._status = LoginStatus(
                    state="error",
                    message="等待登录超时，请重试。",
                    browser_open=False,
                )
                return
            await asyncio.sleep(1.0)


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
    # 不把可能包含本机路径的超长堆栈直接展示给界面。
    detail = " ".join(text.split())
    if len(detail) > 220:
        detail = detail[:220] + "…"
    return f"浏览器登录启动失败：{detail}" if detail else "浏览器登录启动失败。"
