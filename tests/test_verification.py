from __future__ import annotations

import asyncio
import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

import xianyu_crawler.verification as verification_module
from xianyu_crawler.captcha import CaptchaSolveResult
from xianyu_crawler.config import chromium_launch_args, configure_browser_path
from xianyu_crawler.exceptions import NotLoggedInError
from xianyu_crawler.verification import (
    VerificationManager,
    detail_response_succeeded,
)

ITEM_ID = "1234567890123"

SLIDER_PAGE = """
<style>
  body { margin: 0; padding: 80px; }
  #nc_1_wrapper { width: 340px; height: 72px; }
  #nc_1_n1t { position: relative; width: 320px; height: 40px; background: #eee; }
  #nc_1_n1z {
    position: absolute; left: 0; top: 0; width: 40px; height: 40px;
    background: #3b82f6; cursor: pointer;
  }
  #nc_1__scale_text {
    position: absolute; left: 48px; top: 10px; font: 14px sans-serif;
    pointer-events: none;
  }
</style>
<div id="nc_1_wrapper">
  <div id="nc_1_n1t">
    <span id="nc_1__scale_text">请按住滑块，拖动到最右边</span>
    <span id="nc_1_n1z"></span>
  </div>
</div>
<script>
  (() => {
    const track = document.getElementById("nc_1_n1t");
    const button = document.getElementById("nc_1_n1z");
    const wrapper = document.getElementById("nc_1_wrapper");
    let dragging = false;
    let startX = 0;
    let current = 0;
    const max = () => track.clientWidth - button.clientWidth;
    button.addEventListener("mousedown", (event) => {
      dragging = true;
      startX = event.clientX;
    });
    document.addEventListener("mousemove", (event) => {
      if (!dragging) return;
      current = Math.max(0, Math.min(max(), event.clientX - startX));
      button.style.left = current + "px";
    });
    document.addEventListener("mouseup", () => {
      if (!dragging) return;
      dragging = false;
      if (current >= max() - 4) {
        wrapper.style.display = "none";
        fetch("/h5/mtop.taobao.idle.pc.detail/1.0/?itemId=__ITEM_ID__", { method: "POST" });
      } else {
        current = 0;
        button.style.left = "0px";
      }
    });
  })();
</script>
""".replace("__ITEM_ID__", ITEM_ID)


@pytest.mark.parametrize(
    ("payload", "item_id", "expected"),
    [
        (
            {"ret": ["SUCCESS::调用成功"], "data": {"itemDO": {"itemId": ITEM_ID}}},
            ITEM_ID,
            True,
        ),
        (
            {
                "ret": ["SUCCESS::调用成功"],
                "data": {"itemDetailDO": {"itemDO": {"itemId": int(ITEM_ID)}}},
            },
            ITEM_ID,
            True,
        ),
        (
            {"ret": ["SUCCESS::调用成功"], "data": {"itemDO": {"itemId": "99999999999"}}},
            ITEM_ID,
            False,
        ),
        (
            {"ret": ["RGV587_ERROR::SM::被挤爆啦"], "data": {"url": "https://example.com"}},
            ITEM_ID,
            False,
        ),
        ({"ret": ["SUCCESS::调用成功"], "data": {}}, ITEM_ID, False),
        (None, ITEM_ID, False),
    ],
)
def test_detail_response_succeeded(payload, item_id: str, expected: bool) -> None:
    assert detail_response_succeeded(payload, item_id) is expected


def test_chromium_launch_args_hide_webdriver_marker() -> None:
    configure_browser_path()

    async def probe():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                headless=True,
                args=chromium_launch_args(),
            )
            try:
                page = await browser.new_page()
                return await page.evaluate("() => navigator.webdriver")
            finally:
                await browser.close()

    try:
        webdriver = asyncio.run(probe())
    except Exception as exc:  # noqa: BLE001 - 浏览器不存在时跳过
        pytest.skip(f"Chromium 不可用：{exc}")

    assert webdriver is False


def test_start_requires_login(empty_store) -> None:
    manager = VerificationManager(empty_store, timeout=10, headless=True)

    with pytest.raises(NotLoggedInError):
        asyncio.run(manager.start(ITEM_ID))
    assert manager.status.state == "idle"
    assert manager.is_running is False


def test_finish_and_cancel_when_idle(store) -> None:
    manager = VerificationManager(store, timeout=10)

    assert asyncio.run(manager.finish()).state == "idle"
    assert asyncio.run(manager.cancel()).state == "idle"
    assert manager.is_running is False


def test_status_is_a_copy(store) -> None:
    manager = VerificationManager(store, timeout=10)
    copied = manager.status
    copied.message = "被外部修改"
    assert manager.status.message == ""


class _LocalHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args) -> None:  # noqa: A002 - 保持标准库签名
        return

    def _send(self, status: int, body: bytes, content_type: str, cookies: tuple[str, ...] = ()) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - 标准库要求
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/item":
            auto = (query.get("auto") or ["0"])[0] == "1"
            script = ""
            if auto:
                script = (
                    "<script>"
                    f"fetch('/h5/mtop.taobao.idle.pc.detail/1.0/?itemId={ITEM_ID}', "
                    "{method: 'POST'});"
                    "</script>"
                )
            elif (query.get("auto") or ["0"])[0] == "2":
                script = SLIDER_PAGE
            html = f"<!doctype html><html><body>{script}</body></html>".encode()
            self._send(200, html, "text/html; charset=utf-8")
            return
        if parsed.path.startswith("/h5/mtop.taobao.idle.pc.detail/"):
            payload = {
                "ret": ["SUCCESS::调用成功"],
                "data": {"itemDO": {"itemId": ITEM_ID, "title": "本地验证页面"}},
            }
            body = json.dumps(payload).encode()
            self._send(
                200,
                body,
                "application/json",
                cookies=("verify_test=ok; Path=/",),
            )
            return
        self._send(204, b"", "text/plain")

    def do_POST(self) -> None:  # noqa: N802 - 标准库要求
        self.do_GET()


@contextmanager
def _local_item_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def _wait_for_state(manager, states: set[str], timeout: float = 25.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = manager.status
        if status.state in states:
            return status
        await asyncio.sleep(0.05)
    return manager.status


async def _wait_task_done(manager, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while manager.is_running and time.monotonic() < deadline:
        await asyncio.sleep(0.05)


async def _wait_auto_state(manager, states: set[str], timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = manager.status
        if status.auto_state in states:
            return status
        await asyncio.sleep(0.05)
    return manager.status


def _skip_if_browser_unavailable(status) -> None:
    if status.state == "error" and ("Chromium" in status.message or "无法启动有界面浏览器" in status.message):
        pytest.skip(status.message)


def test_verification_auto_success_saves_captured_payload(store, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(verification_module, "DATA_DIR", tmp_path / "runtime")
    callbacks: list[bool] = []
    with _local_item_server() as port:
        manager = VerificationManager(
            store,
            timeout=20,
            headless=True,
            on_success=lambda: callbacks.append(True),
            item_url_template=f"http://127.0.0.1:{port}/item?id={{item_id}}&auto=1",
        )

        async def scenario():
            await manager.start(ITEM_ID)
            try:
                status = await _wait_for_state(manager, {"waiting", "success", "error", "cancelled"})
                if status.state == "waiting":
                    status = await _wait_for_state(manager, {"success", "error", "cancelled"})
                await _wait_task_done(manager)
                return status
            finally:
                await manager.shutdown()

        status = asyncio.run(scenario())

    _skip_if_browser_unavailable(status)
    assert status.state == "success", status.message
    assert callbacks == [True]
    payload = manager.take_captured_payload(ITEM_ID)
    assert payload is not None
    assert payload["ret"] == ["SUCCESS::调用成功"]
    assert store.cookie_value("verify_test") == "ok"
    assert store.status().source == "browser_verification"


def test_verification_manual_finish_and_cancel(store, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(verification_module, "DATA_DIR", tmp_path / "runtime")
    callbacks: list[bool] = []
    with _local_item_server() as port:
        manager = VerificationManager(
            store,
            timeout=20,
            headless=True,
            auto_verify=False,
            on_success=lambda: callbacks.append(True),
            item_url_template=f"http://127.0.0.1:{port}/item?id={{item_id}}&auto=0",
        )

        async def scenario():
            try:
                await manager.start(ITEM_ID)
                waiting = await _wait_for_state(manager, {"waiting", "success", "error", "cancelled"})
                if waiting.state != "waiting":
                    return waiting, waiting
                await manager.finish()
                finished = await _wait_for_state(manager, {"success", "error", "cancelled"})
                await _wait_task_done(manager)

                await manager.start(ITEM_ID)
                waiting_again = await _wait_for_state(manager, {"waiting", "success", "error", "cancelled"})
                if waiting_again.state != "waiting":
                    return waiting, waiting_again
                cancelled = await manager.cancel()
                await _wait_task_done(manager)
                return finished, cancelled
            finally:
                await manager.shutdown()

        finished, cancelled = asyncio.run(scenario())

    _skip_if_browser_unavailable(finished)
    assert finished.state == "success", finished.message
    assert manager.take_captured_payload(ITEM_ID) is None
    assert store.status().source == "browser_verification"
    assert cancelled.state == "cancelled"
    assert callbacks == [True]
    assert manager.is_running is False


def test_verification_auto_solves_slider(store, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(verification_module, "DATA_DIR", tmp_path / "runtime")
    callbacks: list[bool] = []
    with _local_item_server() as port:
        manager = VerificationManager(
            store,
            timeout=30,
            headless=True,
            auto_verify=True,
            max_attempts=3,
            auto_wait_seconds=15,
            on_success=lambda: callbacks.append(True),
            item_url_template=f"http://127.0.0.1:{port}/item?id={{item_id}}&auto=2",
        )

        async def scenario():
            await manager.start(ITEM_ID)
            try:
                status = await _wait_for_state(
                    manager,
                    {"waiting", "success", "error", "cancelled"},
                )
                if status.state == "waiting":
                    status = await _wait_for_state(
                        manager,
                        {"success", "error", "cancelled"},
                    )
                await _wait_task_done(manager)
                return manager.status
            finally:
                await manager.shutdown()

        status = asyncio.run(scenario())

    _skip_if_browser_unavailable(status)
    assert status.state == "success", status.message
    assert status.auto_verify is True
    assert status.attempts >= 1
    assert callbacks == [True]
    payload = manager.take_captured_payload(ITEM_ID)
    assert payload is not None
    assert payload["ret"] == ["SUCCESS::调用成功"]
    assert store.cookie_value("verify_test") == "ok"


def test_verification_auto_failure_keeps_manual_finish(
    store,
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(verification_module, "DATA_DIR", tmp_path / "runtime")
    callbacks: list[bool] = []

    class FailingSolver:
        def __init__(self) -> None:
            self.calls = 0

        async def solve(self, page, *, should_stop, is_complete, on_progress=None, timeout=20):
            self.calls += 1
            return CaptchaSolveResult("failed", 2, "模拟验证失败。")

    solver = FailingSolver()
    with _local_item_server() as port:
        manager = VerificationManager(
            store,
            timeout=30,
            headless=True,
            auto_verify=True,
            auto_wait_seconds=10,
            solver=solver,  # type: ignore[arg-type]
            on_success=lambda: callbacks.append(True),
            item_url_template=f"http://127.0.0.1:{port}/item?id={{item_id}}&auto=0",
        )

        async def scenario():
            await manager.start(ITEM_ID)
            try:
                status = await _wait_for_state(
                    manager,
                    {"waiting", "success", "error", "cancelled"},
                )
                if status.state == "waiting":
                    await _wait_auto_state(manager, {"failed"})
                    await manager.finish()
                    await _wait_for_state(
                        manager,
                        {"success", "error", "cancelled"},
                    )
                await _wait_task_done(manager)
                return manager.status
            finally:
                await manager.shutdown()

        status = asyncio.run(scenario())

    _skip_if_browser_unavailable(status)
    assert status.state == "success", status.message
    assert solver.calls == 1
    assert callbacks == [True]
