from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from xianyu_crawler.exceptions import ItemNotFoundError
from xianyu_crawler.models import Item, ItemDetail, SearchResult, VerifyStatus
from xianyu_crawler.session_store import SessionStore
from xianyu_crawler.web import create_app


def _build_client(tmp_path):
    store = SessionStore(tmp_path / "session.json")
    app = create_app(store=store)
    return store, TestClient(app)


def test_gui_and_health_are_served(tmp_path) -> None:
    _store, client = _build_client(tmp_path)
    with client:
        index = client.get("/")
        assert index.status_code == 200
        assert "闲鱼商品爬虫" in index.text
        assert client.get("/static/app.js").status_code == 200
        assert client.get("/api/health").json() == {"status": "ok"}


def test_initial_status_is_unauthenticated(tmp_path) -> None:
    _store, client = _build_client(tmp_path)
    with client:
        payload = client.get("/api/status").json()
        assert payload["session"]["authenticated"] is False
        assert payload["login"]["state"] == "idle"
        assert payload["login_active"] is False


def test_search_requires_login_and_returns_structured_error(tmp_path) -> None:
    _store, client = _build_client(tmp_path)
    with client:
        response = client.post("/api/search", json={"keyword": "iPhone"})
        assert response.status_code == 401
        body = response.json()
        assert body["error"]["code"] == "not_logged_in"
        assert "登录" in body["error"]["message"]


def test_search_validation_message_is_chinese(tmp_path) -> None:
    _store, client = _build_client(tmp_path)
    with client:
        response = client.post("/api/search", json={"keyword": "  "})
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"
        assert "关键词不能为空" in response.json()["error"]["message"]

        response = client.post(
            "/api/search",
            json={"keyword": "手机", "min_price": 500, "max_price": 100},
        )
        assert response.status_code == 422
        assert "最高价不能低于最低价" in response.json()["error"]["message"]


def test_cookie_import_updates_status_and_logout_clears_it(tmp_path) -> None:
    _store, client = _build_client(tmp_path)
    with client:
        imported = client.post(
            "/api/auth/import",
            json={"text": "unb=123456; cookie2=session; _m_h5_tk=token_abc"},
        )
        assert imported.status_code == 200
        session = imported.json()["session"]
        assert session["authenticated"] is True
        assert session["user_id"] == "123456"
        assert session["token_masked"] == "••••••"

        stale = client.post(
            "/api/auth/import",
            json={"text": "cookie2=not-logged-in"},
        )
        assert stale.status_code == 400
        assert stale.json()["error"]["code"] == "invalid_cookie"

        logged_out = client.post("/api/auth/logout")
        assert logged_out.status_code == 200
        assert logged_out.json()["session"]["authenticated"] is False


def test_meta_contains_mcp_config_without_secrets(tmp_path) -> None:
    _store, client = _build_client(tmp_path)
    with client:
        meta = client.get("/api/meta").json()
        server = meta["mcp_config"]["mcpServers"]["xianyu-crawler"]
        assert server["args"][-1] == "mcp"
        assert meta["mcp_http_url"].endswith("/mcp")
        assert "cookie" not in str(meta).lower()


class RecordingService:
    def __init__(self, store) -> None:
        self.store = store
        self.queries = []
        self.detail_calls: list[str] = []

    async def search(self, query) -> SearchResult:
        self.queries.append(query)
        return SearchResult(
            keyword=query.keyword,
            page=query.page,
            page_size=query.page_size,
            pages_fetched=1,
            total=1500,
            has_more=query.page < 50,
            items=[
                Item(
                    id=f"page-{query.page}",
                    title=f"第 {query.page} 页商品",
                    price=99.0,
                    price_text="¥99",
                    location="广东 深圳",
                    url=f"https://www.goofish.com/item?id=page-{query.page}",
                )
            ],
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    async def get_detail(self, item_id: str) -> ItemDetail:
        self.detail_calls.append(item_id)
        if item_id == "99999999999":
            raise ItemNotFoundError("商品不存在或已被删除。")
        return ItemDetail(
            id=item_id,
            title="商品详情测试",
            url=f"https://www.goofish.com/item?id={item_id}",
            price=123.0,
            price_text="¥123",
            description="第一行\n第二行",
            tags=["验货宝"],
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    async def aclose(self) -> None:
        pass


def test_search_api_supports_pagination_without_page_count(tmp_path) -> None:
    store = SessionStore(tmp_path / "session.json")
    service = RecordingService(store)
    app = create_app(store=store, service=service)

    with TestClient(app) as client:
        response = client.post(
            "/api/search",
            json={"keyword": "iPhone", "page": 2, "page_size": 30},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["page"] == 2
    assert payload["total"] == 1500
    assert payload["page_size"] == 30
    assert service.queries[0].page == 2
    # GUI 只请求当前页，不再提交抓取页数；后端默认 pages=1。
    assert service.queries[0].pages == 1


def test_detail_api_requires_login(tmp_path) -> None:
    _store, client = _build_client(tmp_path)
    with client:
        response = client.get("/api/items/1234567890123")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_logged_in"


def test_detail_api_rejects_invalid_item_id(tmp_path) -> None:
    _store, client = _build_client(tmp_path)
    with client:
        response = client.get("/api/items/not-an-id")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_argument"


def test_detail_api_returns_detail_and_maps_not_found(tmp_path) -> None:
    store = SessionStore(tmp_path / "session.json")
    store.import_cookie_text("unb=2200000001; cookie2=test; _m_h5_tk=token_1")
    service = RecordingService(store)
    app = create_app(store=store, service=service)

    with TestClient(app) as client:
        response = client.get("/api/items/1234567890123")
        missing = client.get("/api/items/99999999999")

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "1234567890123"
    assert payload["title"] == "商品详情测试"
    assert payload["price_text"] == "¥123"
    assert payload["description"] == "第一行\n第二行"
    assert service.detail_calls[0] == "1234567890123"

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "item_not_found"


class FakeVerifyManager:
    def __init__(self, captured: dict | None = None) -> None:
        self._status = VerifyStatus()
        self.started: list[str] = []
        self.finished = 0
        self.cancelled = 0
        self.shutdown_calls = 0
        self.captured = captured or {}

    @property
    def is_running(self) -> bool:
        return self._status.state in {"launching", "waiting"}

    @property
    def status(self) -> VerifyStatus:
        return self._status

    async def start(self, item_id: str) -> VerifyStatus:
        self.started.append(item_id)
        self._status = VerifyStatus(
            state="waiting",
            message="等待人工验证",
            browser_open=True,
            item_id=item_id,
        )
        return self._status

    async def finish(self) -> VerifyStatus:
        if self._status.state == "waiting":
            self.finished += 1
            self._status = VerifyStatus(
                state="success",
                message="验证完成",
                browser_open=False,
                item_id=self._status.item_id,
            )
        return self._status

    async def cancel(self) -> VerifyStatus:
        if self.is_running:
            self.cancelled += 1
            self._status = VerifyStatus(
                state="cancelled",
                message="已取消验证",
                browser_open=False,
                item_id=self._status.item_id,
            )
        return self._status

    async def shutdown(self) -> None:
        self.shutdown_calls += 1

    def take_captured_payload(self, item_id: str) -> dict | None:
        return self.captured.pop(item_id, None)


def _auth_store(tmp_path) -> SessionStore:
    store = SessionStore(tmp_path / "session.json")
    store.import_cookie_text("unb=2200000001; cookie2=test; _m_h5_tk=token_1")
    return store


def test_verify_api_requires_login_before_starting(tmp_path) -> None:
    store = SessionStore(tmp_path / "session.json")
    fake = FakeVerifyManager()
    app = create_app(store=store, verification_manager=fake)  # type: ignore[arg-type]

    with TestClient(app) as client:
        status = client.get("/api/verify/status")
        response = client.post("/api/items/1234567890123/verify")

    assert status.status_code == 200
    assert status.json()["state"] == "idle"
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_logged_in"
    assert fake.started == []


def test_verify_flow_endpoints_and_item_id_validation(tmp_path) -> None:
    store = _auth_store(tmp_path)
    service = RecordingService(store)
    fake = FakeVerifyManager()
    app = create_app(store=store, service=service, verification_manager=fake)  # type: ignore[arg-type]

    with TestClient(app) as client:
        invalid = client.post("/api/items/not-an-id/verify")
        started = client.post("/api/items/1234567890123/verify")
        finished = client.post("/api/verify/finish")
        restarted = client.post("/api/items/1234567890123/verify")
        cancelled = client.post("/api/verify/cancel")

    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_argument"
    assert started.status_code == 200
    assert started.json()["state"] == "waiting"
    assert started.json()["item_id"] == "1234567890123"
    assert finished.status_code == 200
    assert finished.json()["state"] == "success"
    assert restarted.status_code == 200
    assert restarted.json()["state"] == "waiting"
    assert cancelled.status_code == 200
    assert cancelled.json()["state"] == "cancelled"
    assert fake.started == ["1234567890123", "1234567890123"]
    assert fake.finished == 1
    assert fake.cancelled == 1
    assert fake.shutdown_calls == 1


def test_verify_start_is_blocked_while_login_browser_is_running(tmp_path) -> None:
    class BusyLoginManager:
        is_running = True

        async def start(self):
            raise AssertionError("不应在浏览器忙碌时启动登录")

        async def cancel(self) -> None:
            pass

        async def shutdown(self) -> None:
            pass

        def reset(self, message: str = "") -> None:
            pass

        @property
        def status(self):
            from xianyu_crawler.models import LoginStatus

            return LoginStatus(state="waiting")

    store = _auth_store(tmp_path)
    fake = FakeVerifyManager()
    app = create_app(
        store=store,
        login_manager=BusyLoginManager(),  # type: ignore[arg-type]
        verification_manager=fake,  # type: ignore[arg-type]
    )

    with TestClient(app) as client:
        response = client.post("/api/items/1234567890123/verify")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "browser_busy"
    assert fake.started == []


def test_login_is_blocked_while_verification_is_active(tmp_path) -> None:
    store = SessionStore(tmp_path / "session.json")
    fake = FakeVerifyManager()
    fake._status = VerifyStatus(state="waiting", browser_open=True, item_id="1234567890123")
    app = create_app(store=store, verification_manager=fake)  # type: ignore[arg-type]

    with TestClient(app) as client:
        response = client.post("/api/auth/login")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "browser_busy"


def test_session_changes_are_blocked_while_verification_is_active(tmp_path) -> None:
    store = _auth_store(tmp_path)
    fake = FakeVerifyManager()
    fake._status = VerifyStatus(state="waiting", browser_open=True, item_id="1234567890123")
    app = create_app(store=store, verification_manager=fake)  # type: ignore[arg-type]

    with TestClient(app) as client:
        imported = client.post(
            "/api/auth/import",
            json={"text": "unb=42; cookie2=new; _m_h5_tk=updated_1"},
        )
        logged_out = client.post("/api/auth/logout")

    assert imported.status_code == 409
    assert imported.json()["error"]["code"] == "browser_busy"
    assert logged_out.status_code == 409
    assert logged_out.json()["error"]["code"] == "browser_busy"
    assert store.is_authenticated is True


def test_default_verification_manager_keeps_detail_cooldown_callback(tmp_path) -> None:
    store = _auth_store(tmp_path)

    class CooldownService(RecordingService):
        def __init__(self, service_store) -> None:
            super().__init__(service_store)
            self.cleared = 0

        def clear_detail_cooldown(self) -> None:
            self.cleared += 1

    service = CooldownService(store)
    app = create_app(store=store, service=service)  # type: ignore[arg-type]
    manager = app.state.verification_manager

    assert callable(manager.on_success)
    manager.on_success()
    assert service.cleared == 1


def test_detail_route_prefers_payload_captured_by_browser_verification(
    tmp_path,
    detail_payload,
) -> None:
    store = _auth_store(tmp_path)
    service = RecordingService(store)
    fake = FakeVerifyManager(captured={"1234567890123": detail_payload})
    app = create_app(store=store, service=service, verification_manager=fake)  # type: ignore[arg-type]

    with TestClient(app) as client:
        response = client.get("/api/items/1234567890123")

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "1234567890123"
    assert payload["title"] == "iPhone 15 Pro 256G 国行 原色钛金属"
    assert service.detail_calls == []
    assert "1234567890123" not in fake.captured
