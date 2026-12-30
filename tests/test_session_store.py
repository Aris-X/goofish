from __future__ import annotations

import json
import os
import stat

import httpx
import pytest

from xianyu_crawler.session_store import SessionStore


def test_saved_session_is_authenticated_and_masked(store) -> None:
    status = store.status()

    assert status.authenticated is True
    assert status.has_cookies is True
    assert status.has_token is True
    assert status.user_id == "2200000001"
    assert status.token_masked == "aaaa…dddd"
    assert "aaaabbbb" not in status.token_masked
    assert status.source == "test"
    assert store.token == "aaaabbbbccccdddd"
    assert store.user_agent == "TestBrowser/1.0"


def test_session_file_is_private(store) -> None:
    if os.name != "posix":
        pytest.skip("POSIX 权限位测试")
    mode = stat.S_IMODE(store.path.stat().st_mode)
    assert mode == 0o600


def test_storage_state_returns_an_independent_copy(store) -> None:
    state = store.storage_state()

    assert {cookie["name"] for cookie in state["cookies"]} >= {
        "unb",
        "cookie2",
        "_m_h5_tk",
    }
    assert isinstance(state["origins"], list)

    state["cookies"].clear()
    assert store.cookies
    assert store.is_authenticated


def test_reload_preserves_session(store) -> None:
    reloaded = SessionStore(store.path)
    assert reloaded.is_authenticated
    assert reloaded.token == "aaaabbbbccccdddd"
    assert reloaded.user_agent == "TestBrowser/1.0"


def test_second_process_sees_updated_session(store) -> None:
    # 模拟 MCP 进程：启动时加载旧会话，之后 GUI 进程写入新会话。
    other_process = SessionStore(store.path)
    assert other_process.is_authenticated

    store.clear()
    assert other_process.is_authenticated is False
    assert other_process.cookies == []

    store.import_cookie_text("unb=42; cookie2=new; _m_h5_tk=updated_1")
    assert other_process.is_authenticated is True
    assert other_process.user_id == "42"
    assert other_process.token == "updated"


def test_reload_does_not_change_revision_when_file_is_unchanged(store) -> None:
    revision = store.revision
    store.refresh_if_changed()
    store.refresh_if_changed()
    assert store.revision == revision


def test_guest_cookies_are_not_authenticated(tmp_path) -> None:
    guest = SessionStore(tmp_path / "guest.json")
    guest.save_storage_state(
        {
            "cookies": [
                {
                    "name": "cookie2",
                    "value": "guest",
                    "domain": ".goofish.com",
                    "path": "/",
                },
                {
                    "name": "_m_h5_tk",
                    "value": "guesttoken_123",
                    "domain": ".goofish.com",
                    "path": "/",
                },
            ]
        }
    )
    assert guest.has_cookies
    assert guest.status().authenticated is False


def test_clear_removes_credentials(store) -> None:
    store.clear()
    assert store.status().authenticated is False
    assert store.status().has_cookies is False
    assert store.cookies == []


def test_merge_response_cookie_refreshes_token(store) -> None:
    revision = store.revision
    jar = httpx.Cookies()
    jar.set("_m_h5_tk", "eeeeffffgggghhhh_999", domain="h5api.m.goofish.com", path="/")
    store.merge_response_cookies(jar)

    assert store.revision > revision
    assert store.token == "eeeeffffgggghhhh"
    token_cookies = [cookie for cookie in store.cookies if cookie["name"] == "_m_h5_tk"]
    # 子域刷新会合并掉旧的闲鱼主域 token，避免请求头出现两份同名令牌。
    assert len(token_cookies) == 1
    assert token_cookies[0]["value"] == "eeeeffffgggghhhh_999"


def test_merge_ignores_empty_response_cookies(store) -> None:
    revision = store.revision
    store.merge_response_cookies(httpx.Cookies())
    assert store.revision == revision


def test_import_cookie_header(empty_store) -> None:
    empty_store.import_cookie_text("Cookie: unb=99001; cookie2=abc%3D; _m_h5_tk=newtoken_777; foo=bar")

    assert empty_store.is_authenticated
    assert empty_store.token == "newtoken"
    assert empty_store.cookie_value("foo") == "bar"
    assert empty_store.status().source == "imported_cookie"


def test_import_storage_state_json(empty_store, cookie_rows) -> None:
    empty_store.import_cookie_text(
        json.dumps({"cookies": cookie_rows, "origins": [{"origin": "https://www.goofish.com"}]})
    )
    assert empty_store.is_authenticated
    assert empty_store.user_id == "2200000001"


def test_import_simple_name_value_json(empty_store) -> None:
    empty_store.import_cookie_text('{"unb": "1", "cookie2": "x", "_m_h5_tk": "tok_1"}')
    assert empty_store.is_authenticated
    assert empty_store.token == "tok"


def test_import_rejects_cookie_without_login(empty_store) -> None:
    with pytest.raises(ValueError, match="unb"):
        empty_store.import_cookie_text("cookie2=abc; _m_h5_tk=guest_1")


@pytest.mark.parametrize("text", ["", "not a cookie", "{bad json", '{"foo": {"bar": 1}}'])
def test_import_rejects_malformed_input(empty_store, text: str) -> None:
    with pytest.raises(ValueError):
        empty_store.import_cookie_text(text)


def test_corrupted_session_file_is_treated_as_empty(tmp_path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    broken = SessionStore(path)
    assert broken.status().authenticated is False
    assert broken.cookies == []
