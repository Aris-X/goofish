"""登录会话（Cookie / Storage State）的本地安全存储。"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .config import SESSION_FILE, ensure_data_dir
from .models import SessionStatus

SESSION_VERSION = 1
DEFAULT_COOKIE_DOMAIN = ".goofish.com"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cookie_has_value(cookie: dict[str, Any]) -> bool:
    return isinstance(cookie.get("value"), str) and bool(cookie["value"])


class SessionStore:
    """管理 ``data/session.json``。

    文件同时保存 Playwright storage state 的 cookies 与 origins，以及登录来源、
    浏览器 UA 等元数据。完整凭据只落在本文件，不通过 API 返回。
    """

    def __init__(self, path: str | Path = SESSION_FILE) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._data = self._empty()
        self._loaded_signature: tuple[int, int, int] | None = None
        self.revision = 0
        self.reload()

    @staticmethod
    def _empty() -> dict[str, Any]:
        now = _utc_now()
        return {
            "version": SESSION_VERSION,
            "cookies": [],
            "origins": [],
            "user_agent": None,
            "source": None,
            "created_at": now,
            "updated_at": None,
        }

    def reload(self) -> None:
        with self._lock:
            self._loaded_signature = self._file_signature()
            if not self.path.is_file():
                self._data = self._empty()
                self.revision += 1
                return
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                # 损坏的会话文件不应导致整个应用无法启动。
                self._data = self._empty()
                self.revision += 1
                return
            if not isinstance(data, dict):
                self._data = self._empty()
                self.revision += 1
                return
            normalized = self._empty()
            normalized.update(data)
            normalized["cookies"] = self._normalize_cookies(data.get("cookies"))
            normalized["origins"] = data.get("origins") if isinstance(data.get("origins"), list) else []
            self._data = normalized
            self.revision += 1

    def refresh_if_changed(self) -> None:
        """GUI 与 MCP 可能运行在不同进程；发现会话文件被更新时自动重载。"""

        with self._lock:
            if self._file_signature() != self._loaded_signature:
                self.reload()

    def _file_signature(self) -> tuple[int, int, int] | None:
        try:
            stat = self.path.stat()
        except OSError:
            return None
        return (
            getattr(stat, "st_ino", 0),
            stat.st_mtime_ns,
            stat.st_size,
        )

    # ------------------------------------------------------------------
    # 读取
    # ------------------------------------------------------------------
    @property
    def cookies(self) -> list[dict[str, Any]]:
        self.refresh_if_changed()
        with self._lock:
            return deepcopy(self._data.get("cookies") or [])

    @property
    def user_agent(self) -> str | None:
        self.refresh_if_changed()
        with self._lock:
            value = self._data.get("user_agent")
            return value if isinstance(value, str) and value else None

    def storage_state(self) -> dict[str, Any]:
        """返回可交给 Playwright 的存储状态副本（Cookie 与 localStorage）。"""

        self.refresh_if_changed()
        with self._lock:
            return {
                "cookies": deepcopy(self._data.get("cookies") or []),
                "origins": deepcopy(self._data.get("origins") or []),
            }

    def cookie_value(self, name: str, *, domain_hint: str = "goofish.com") -> str | None:
        """同名 Cookie 可能属于不同域，优先选择闲鱼域。"""

        self.refresh_if_changed()
        with self._lock:
            cookies = [
                cookie
                for cookie in self._data.get("cookies", [])
                if cookie.get("name") == name and _cookie_has_value(cookie)
            ]
        if not cookies:
            return None
        preferred = [cookie for cookie in cookies if domain_hint in str(cookie.get("domain") or "").lower()]
        chosen = (preferred or cookies)[-1]
        return str(chosen.get("value"))

    @property
    def token(self) -> str:
        """mtop 签名用的 ``_m_h5_tk`` 前半段 token。"""

        raw = self.cookie_value("_m_h5_tk") or ""
        return raw.split("_", 1)[0]

    @property
    def user_id(self) -> str | None:
        return self.cookie_value("unb") or self.cookie_value("uid") or None

    @property
    def has_cookies(self) -> bool:
        return bool(self.cookies)

    @property
    def is_authenticated(self) -> bool:
        """``unb`` 是闲鱼登录态的可靠标志；访客也会有 cookie2/token。"""

        has_user = bool(self.cookie_value("unb"))
        has_session = bool(self.cookie_value("cookie2") or self.cookie_value("_m_h5_tk"))
        return has_user and has_session

    def status(self) -> SessionStatus:
        self.refresh_if_changed()
        with self._lock:
            token = self.token
            updated_at = self._data.get("updated_at")
            parsed_updated_at: datetime | None = None
            if isinstance(updated_at, str):
                try:
                    parsed_updated_at = datetime.fromisoformat(updated_at)
                except ValueError:
                    parsed_updated_at = None
            return SessionStatus(
                authenticated=self.is_authenticated,
                has_cookies=self.has_cookies,
                has_token=bool(token),
                user_id=self.user_id,
                token_masked=self._mask(token),
                updated_at=parsed_updated_at,
                source=self._data.get("source"),
            )

    @staticmethod
    def _mask(value: str) -> str | None:
        if not value:
            return None
        if len(value) <= 8:
            return "••••••"
        return f"{value[:4]}…{value[-4:]}"

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------
    def save_storage_state(
        self,
        state: dict[str, Any],
        *,
        source: str = "browser_login",
        user_agent: str | None = None,
    ) -> None:
        cookies = self._normalize_cookies(state.get("cookies"))
        if not cookies:
            raise ValueError("浏览器没有返回任何 Cookie，登录可能未完成")
        origins = state.get("origins") if isinstance(state.get("origins"), list) else []
        with self._lock:
            created_at = self._data.get("created_at") or _utc_now()
            self._data = {
                "version": SESSION_VERSION,
                "cookies": cookies,
                "origins": origins,
                "user_agent": user_agent or self._data.get("user_agent"),
                "source": source,
                "created_at": created_at,
                "updated_at": _utc_now(),
            }
            self._save()

    def import_cookie_text(self, text: str) -> None:
        """导入 Cookie 头、Cookie 数组或 Playwright storage state JSON。"""

        raw = text.strip()
        if not raw:
            raise ValueError("Cookie 内容为空")

        if raw.startswith("{") or raw.startswith("["):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError("Cookie JSON 格式不正确") from exc
            state = self._state_from_json(parsed)
        else:
            cookies = self._parse_cookie_header(raw)
            state = {"cookies": cookies, "origins": []}

        cookies = self._normalize_cookies(state.get("cookies"))
        if not cookies:
            raise ValueError("未解析到任何 Cookie")
        if not any(cookie["name"] == "unb" and cookie["value"] for cookie in cookies):
            raise ValueError("Cookie 中缺少登录凭据 unb，请粘贴已登录状态下的完整 Cookie")

        with self._lock:
            self._data = {
                "version": SESSION_VERSION,
                "cookies": cookies,
                "origins": state.get("origins") if isinstance(state.get("origins"), list) else [],
                # 导入的 Cookie 可能来自另一个浏览器；默认 UA 或环境变量覆盖更安全。
                "user_agent": None,
                "source": "imported_cookie",
                "created_at": _utc_now(),
                "updated_at": _utc_now(),
            }
            self._save()

    def merge_response_cookies(self, cookies: httpx.Cookies) -> None:
        """把接口响应里的 Set-Cookie（主要是刷新后的 _m_h5_tk）写回会话。"""

        incoming = [cookie for cookie in cookies.jar]
        if not incoming:
            return
        with self._lock:
            self.refresh_if_changed()
            merged = self._normalize_cookies(self._data.get("cookies"))
            changed = False
            for jar_cookie in incoming:
                name = jar_cookie.name
                value = jar_cookie.value or ""
                domain = jar_cookie.domain or DEFAULT_COOKIE_DOMAIN
                path = jar_cookie.path or "/"
                entry = {
                    "name": name,
                    "value": value,
                    "domain": domain,
                    "path": path,
                    "expires": jar_cookie.expires,
                    "httpOnly": bool(jar_cookie.has_nonstandard_attr("HttpOnly")),
                    "secure": bool(jar_cookie.secure),
                }
                replaced = False
                for index, existing in enumerate(merged):
                    if (
                        existing["name"] == name
                        and _same_domain(existing.get("domain", ""), domain, name)
                        and existing.get("path") == path
                    ):
                        if existing.get("value") != value:
                            changed = True
                        merged[index] = {**existing, **entry}
                        replaced = True
                        break
                if not replaced:
                    merged.append(entry)
                    changed = True
            if not changed:
                return
            self._data["cookies"] = merged
            self._data["updated_at"] = _utc_now()
            self._save()

    def clear(self) -> None:
        with self._lock:
            self._data = self._empty()
            self._save()

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------
    def _save(self) -> None:
        ensure_data_dir()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._data, ensure_ascii=False, indent=2)
        fd, temp_path = tempfile.mkstemp(
            prefix=f".{self.path.name}.",
            suffix=".tmp",
            dir=str(self.path.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
            try:
                os.chmod(temp_path, 0o600)
            except OSError:
                pass
            os.replace(temp_path, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
            self._loaded_signature = self._file_signature()
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
        self.revision += 1

    @staticmethod
    def _normalize_cookies(value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        result: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        for raw in value:
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or "").strip()
            if not name:
                continue
            cookie = deepcopy(raw)
            cookie["name"] = name
            cookie["value"] = "" if raw.get("value") is None else str(raw.get("value"))
            cookie["domain"] = str(raw.get("domain") or DEFAULT_COOKIE_DOMAIN)
            cookie["path"] = str(raw.get("path") or "/")
            key = (cookie["name"], cookie["domain"], cookie["path"])
            if key in seen:
                # 后出现的同键 Cookie 覆盖前者。
                result = [item for item in result if (item["name"], item["domain"], item["path"]) != key]
            seen.add(key)
            result.append(cookie)
        return result

    @classmethod
    def _state_from_json(cls, parsed: Any) -> dict[str, Any]:
        if isinstance(parsed, list):
            return {"cookies": parsed, "origins": []}
        if isinstance(parsed, dict) and isinstance(parsed.get("cookies"), list):
            return {
                "cookies": parsed["cookies"],
                "origins": parsed.get("origins") if isinstance(parsed.get("origins"), list) else [],
            }
        if isinstance(parsed, dict):
            # 简单 {"name": "value"} 形式
            if parsed and all(isinstance(value, (str, int, float, bool)) for value in parsed.values()):
                return {
                    "cookies": [
                        {
                            "name": str(name),
                            "value": str(value),
                            "domain": DEFAULT_COOKIE_DOMAIN,
                            "path": "/",
                        }
                        for name, value in parsed.items()
                    ],
                    "origins": [],
                }
        raise ValueError("Cookie JSON 结构不受支持")

    @staticmethod
    def _parse_cookie_header(raw: str) -> list[dict[str, Any]]:
        raw = re.sub(r"^\s*cookie\s*:\s*", "", raw, flags=re.IGNORECASE)
        cookies: list[dict[str, Any]] = []
        for part in re.split(r";\s*|\r?\n", raw):
            if not part or "=" not in part:
                continue
            name, value = part.split("=", 1)
            name = name.strip()
            if not name:
                continue
            cookies.append(
                {
                    "name": name,
                    "value": value.strip(),
                    "domain": DEFAULT_COOKIE_DOMAIN,
                    "path": "/",
                }
            )
        return cookies


def _is_goofish_domain(domain: str) -> bool:
    host = domain.lstrip(".").lower()
    return host == "goofish.com" or host.endswith(".goofish.com")


def _same_domain(left: str, right: str, cookie_name: str) -> bool:
    """Set-Cookie 常省略前导点；_m_h5_tk 刷新时还可能在子域与主域间切换。"""

    if left.lstrip(".").lower() == right.lstrip(".").lower():
        return True
    return cookie_name.startswith("_m_h5_tk") and _is_goofish_domain(left) and _is_goofish_domain(right)
