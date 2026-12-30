from __future__ import annotations

import asyncio

from xianyu_crawler.auth import LoginManager, has_login_cookie


def test_guest_cookies_are_not_login() -> None:
    assert has_login_cookie([{"name": "cookie2", "value": "x"}]) is False
    assert (
        has_login_cookie(
            [
                {"name": "cookie2", "value": "x"},
                {"name": "_m_h5_tk", "value": "yxz_1"},
            ]
        )
        is False
    )


def test_unb_with_session_cookie_means_logged_in() -> None:
    assert has_login_cookie(
        [
            {"name": "unb", "value": "123"},
            {"name": "cookie2", "value": "x"},
        ]
    )
    assert has_login_cookie(
        [
            {"name": "unb", "value": "123"},
            {"name": "_m_h5_tk", "value": "tok_1"},
        ]
    )
    assert has_login_cookie([{"name": "unb", "value": ""}]) is False


def test_login_manager_reset_and_status_copy(empty_store) -> None:
    manager = LoginManager(empty_store, timeout=10)
    status = manager.status
    assert status.state == "idle"

    copied = manager.status
    copied.message = "被外部修改"
    assert manager.status.message == ""

    manager.reset("已导入 Cookie")
    assert manager.status.state == "idle"
    assert manager.status.message == "已导入 Cookie"
    assert manager.is_running is False


def test_cancel_when_idle_marks_cancelled(empty_store) -> None:
    manager = LoginManager(empty_store, timeout=10)
    status = asyncio.run(manager.cancel())
    assert status.state == "cancelled"
    assert manager.is_running is False
