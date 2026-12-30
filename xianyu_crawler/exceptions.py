"""带稳定错误码的异常，供 Web 与 MCP 层统一展示。"""

from __future__ import annotations


class XianyuError(Exception):
    code = "xianyu_error"
    status_code = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


class NotLoggedInError(XianyuError):
    code = "not_logged_in"
    status_code = 401


class SessionExpiredError(NotLoggedInError):
    code = "session_expired"


class InvalidItemIdError(XianyuError):
    code = "invalid_argument"
    status_code = 422


class ItemNotFoundError(XianyuError):
    code = "item_not_found"
    status_code = 404


class RiskControlError(XianyuError):
    code = "risk_control"
    status_code = 429


class RiskCooldownError(RiskControlError):
    code = "risk_cooldown"


class NetworkError(XianyuError):
    code = "network_error"
    status_code = 502


class ImageFetchError(XianyuError):
    code = "image_error"
    status_code = 502


class XianyuApiError(XianyuError):
    code = "api_error"
    status_code = 502
