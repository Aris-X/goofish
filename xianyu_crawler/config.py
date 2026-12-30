"""项目路径与环境配置。"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """可选加载项目根目录的 .env；不覆盖已有环境变量。"""

    env_file = PROJECT_ROOT / ".env"
    if not env_file.is_file():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(env_file, override=False)
    except ImportError:  # pragma: no cover - dotenv 由 uvicorn[standard] 带入
        pass


_load_dotenv()

DATA_DIR = Path(os.getenv("XIANYU_DATA_DIR", str(PROJECT_ROOT / "data"))).expanduser().resolve()
SESSION_FILE = Path(os.getenv("XIANYU_SESSION_FILE", str(DATA_DIR / "session.json"))).expanduser().resolve()
LOG_DIR = DATA_DIR / "logs"

DEFAULT_HOST = os.getenv("XIANYU_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.getenv("XIANYU_PORT", "8765"))
MCP_HTTP_HOST = os.getenv("XIANYU_MCP_HOST", "127.0.0.1")
MCP_HTTP_PORT = int(os.getenv("XIANYU_MCP_PORT", "8766"))

LOGIN_TIMEOUT_SECONDS = int(os.getenv("XIANYU_LOGIN_TIMEOUT", "300"))
VERIFY_TIMEOUT_SECONDS = int(os.getenv("XIANYU_VERIFY_TIMEOUT", "300"))
AUTO_VERIFY_ENABLED = os.getenv("XIANYU_AUTO_VERIFY", "1").lower() not in {"0", "false", "no"}
AUTO_VERIFY_MAX_ATTEMPTS = max(1, int(os.getenv("XIANYU_AUTO_VERIFY_ATTEMPTS", "3")))
AUTO_VERIFY_WAIT_SECONDS = float(os.getenv("XIANYU_AUTO_VERIFY_WAIT", "20"))
VERIFY_HEADLESS = os.getenv("XIANYU_VERIFY_HEADLESS", "0").lower() in {"1", "true", "yes"}
REQUEST_TIMEOUT_SECONDS = float(os.getenv("XIANYU_REQUEST_TIMEOUT", "25"))
REQUEST_DELAY_SECONDS = float(os.getenv("XIANYU_REQUEST_DELAY", "1.2"))
VERIFY_SSL = os.getenv("XIANYU_VERIFY_SSL", "1").lower() not in {"0", "false", "no"}
USER_AGENT = os.getenv("XIANYU_USER_AGENT") or None


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def configure_browser_path() -> None:
    """若项目内已安装浏览器，则让 Playwright 自动使用它。

    某些环境无法写入用户主目录，因此 README 也支持把 Chromium 安装到
    ``.browsers/``。若用户按 Playwright 默认方式安装到主目录，则不做干预。
    """

    local_browsers = PROJECT_ROOT / ".browsers"
    if local_browsers.is_dir() and not os.getenv("PLAYWRIGHT_BROWSERS_PATH"):
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(local_browsers)


def chromium_launch_args() -> list[str]:
    """登录与验证窗口共用的 Chromium 启动参数。

    Playwright 默认会让页面暴露 ``navigator.webdriver`` 标记，一些平台会因此
    把自动拖动或用户的手动滑块操作都判定为自动化流量。这里移除该标记，便于
    浏览器验证流程正常工作。
    """

    return [
        "--disable-crash-reporter",
        "--window-size=1280,900",
        "--disable-blink-features=AutomationControlled",
    ]
