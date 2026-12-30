"""阿里 ``nc`` 滑块的自动拖动。

只处理“按住滑块拖到轨道最右边”这一类验证；拼图、点选等识别型验证码会
在原页面保留，交由用户手动完成。求解器不会刷新验证页，因为刷新会丢弃
平台刚签发的挑战，并可能进一步触发风控。
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

logger = logging.getLogger(__name__)

SolveState = Literal["solved", "failed", "not_found", "unsupported", "stopped"]

BUTTON_SELECTORS = (
    "#nc_1_n1z",
    "span[id*='nc_1_n1z']",
    "span.nc-lang-cnt[data-nc-lang='SLIDE']",
    ".btn_slide",
)
TRACK_SELECTORS = ("#nc_1_n1t", ".nc_scale")
INSTRUCTION_SELECTORS = ("#nc_1__scale_text", ".nc-lang-cnt")
REFRESH_SELECTORS = (
    "#nc_1_refresh1",
    ".nc_iconfont.btn_refresh",
    ".errloading",
)
CONTAINER_SELECTORS = (
    "#nc_1_wrapper",
    ".nc-wrapper",
    ".nc-container",
    "#baxia-dialog-content",
)
FAILURE_MARKERS = (
    "验证失败",
    "点击框体重试",
    "滑动验证失败",
    "验证码错误",
    "哎呀，出错了",
)
PUZZLE_MARKERS = ("拼图", "puzzle", "依次点击", "点选")

ProgressCallback = Callable[[str, int], None]
StopCallback = Callable[[], bool]
CompleteCallback = Callable[[], bool]


@dataclass(frozen=True)
class CaptchaSolveResult:
    """一次自动验证的结果。``attempts`` 是实际拖动的次数。"""

    state: SolveState
    attempts: int = 0
    message: str = ""


@dataclass(frozen=True)
class SliderTarget:
    """当前可见滑块所在 frame 及其可拖动距离。"""

    frame: Any
    button: Any
    track: Any
    distance: float
    vertical_span: float
    instruction: str = ""


def human_slider_track(
    distance: float,
    vertical_span: float = 0.0,
    *,
    rng: random.Random | None = None,
    max_interval: float = 0.015,
) -> list[tuple[float, float, float]]:
    """生成带加速、减速与轻微过冲的连续拖动轨迹。

    返回的每一项是 ``(dx, dy, delay)``。``dx``/``dy`` 相对按下位置，``delay``
    是相对上一个事件的等待秒数。轨迹被展开成连续小步，避免鼠标在锚点处
    停顿；终点略微超出可拖动距离，由页面自身钳位。
    """

    if distance <= 0:
        return []
    rng = rng or random.Random()
    duration = rng.uniform(0.62, 1.08)
    anchor_count = rng.randint(9, 13)
    # 人手的落点不会恰好等于轨道末端；少量过冲会被控件钳位。
    overshoot = min(rng.uniform(4.0, 18.0), max(2.0, distance * 0.12))
    target = distance + overshoot
    direction = rng.choice((-1.0, 1.0))

    anchors: list[tuple[float, float, float]] = []
    previous_x = 0.0
    for index in range(1, anchor_count + 1):
        progress = index / anchor_count
        eased = progress * progress * (3.0 - 2.0 * progress)
        x = max(previous_x, target * eased + rng.uniform(-0.45, 0.45))
        # 起点和终点回到轨道中线，中途带轻微 S 形偏移。
        y = direction * vertical_span * 0.35 * math.sin(math.pi * progress)
        y += rng.uniform(-0.6, 0.6) * math.sin(math.pi * progress)
        previous_x = x
        anchors.append((x, y, rng.uniform(0.85, 1.20)))
    if anchors:
        x, y, _ = anchors[-1]
        anchors[-1] = (target, y, _)

    total_weight = sum(point[2] for point in anchors)
    if total_weight <= 0:
        return []
    scale = duration / total_weight

    trajectory: list[tuple[float, float, float]] = []
    previous_x = 0.0
    previous_y = 0.0
    for x, y, delay_weight in anchors:
        segment = max(0.0, delay_weight * scale)
        event_count = max(2, math.ceil(segment / max_interval)) if segment > 0 else 2
        for event_index in range(1, event_count + 1):
            progress = event_index / event_count
            trajectory.append(
                (
                    previous_x + (x - previous_x) * progress,
                    previous_y + (y - previous_y) * progress,
                    segment / event_count,
                )
            )
        previous_x, previous_y = x, y
    return trajectory


class SliderCaptchaSolver:
    """在主页面及所有 iframe 中查找并拖动闲鱼 ``nc`` 滑块。"""

    def __init__(self, *, max_attempts: int = 3) -> None:
        self.max_attempts = max(1, int(max_attempts))

    async def solve(
        self,
        page: Any,
        *,
        should_stop: StopCallback,
        is_complete: CompleteCallback,
        on_progress: ProgressCallback | None = None,
        timeout: float = 20.0,
    ) -> CaptchaSolveResult:
        started = time.monotonic()
        attempts = 0
        saw_slider = False
        deadline = started + max(1.0, timeout)
        rng = random.Random()

        while True:
            if should_stop():
                return CaptchaSolveResult("stopped", attempts)
            if is_complete():
                return CaptchaSolveResult("solved", attempts)
            if time.monotonic() >= deadline:
                if not saw_slider:
                    return CaptchaSolveResult(
                        "not_found",
                        attempts,
                        "未检测到可自动处理的滑块验证。",
                    )
                return CaptchaSolveResult(
                    "failed",
                    attempts,
                    "自动验证在限定时间内未完成。",
                )

            target = await self._find_target(page)
            if target is None:
                await asyncio.sleep(0.5)
                continue
            saw_slider = True
            if _looks_like_puzzle(target.instruction):
                return CaptchaSolveResult(
                    "unsupported",
                    attempts,
                    "检测到拼图/点选类验证码，需要手动完成。",
                )
            if attempts >= self.max_attempts:
                return CaptchaSolveResult(
                    "failed",
                    attempts,
                    f"自动验证已尝试 {attempts} 次，仍未通过。",
                )

            attempts += 1
            if on_progress is not None:
                on_progress(
                    f"正在自动完成滑块验证（第 {attempts}/{self.max_attempts} 次）…",
                    attempts,
                )
            try:
                await self._drag(page, target, rng)
            except Exception as exc:  # noqa: BLE001 - 浏览器关闭等情况交回上层
                logger.debug("自动拖动滑块失败", exc_info=True)
                if should_stop():
                    return CaptchaSolveResult("stopped", attempts)
                return CaptchaSolveResult(
                    "failed",
                    attempts,
                    f"自动拖动失败：{' '.join(str(exc).split())[:160]}",
                )

            outcome = await self._observe(page, should_stop, is_complete)
            if outcome == "stopped":
                return CaptchaSolveResult("stopped", attempts)
            if outcome == "solved":
                return CaptchaSolveResult(
                    "solved",
                    attempts,
                    "自动滑块验证已通过。",
                )

            if attempts >= self.max_attempts:
                return CaptchaSolveResult(
                    "failed",
                    attempts,
                    f"自动验证已尝试 {attempts} 次，仍未通过。",
                )
            if on_progress is not None:
                on_progress(
                    f"第 {attempts} 次自动验证未通过，正在重试…",
                    attempts,
                )
            recovered = await self._recover(page)
            if recovered:
                await asyncio.sleep(rng.uniform(0.5, 1.0))
                continue
            if not await self._has_visible_slider(page):
                # 控件在恢复期间消失，通常表示平台已经放行。
                return CaptchaSolveResult(
                    "solved",
                    attempts,
                    "自动滑块验证已通过。",
                )
            return CaptchaSolveResult(
                "failed",
                attempts,
                "滑块未能复位，已停止自动重试。",
            )

    async def _find_target(self, page: Any) -> SliderTarget | None:
        for frame in _iter_frames(page):
            button = await _first_visible(frame, BUTTON_SELECTORS)
            if button is None:
                continue
            track = await _first_visible(frame, TRACK_SELECTORS)
            if track is None:
                continue
            try:
                button_box = await button.bounding_box()
                track_box = await track.bounding_box()
            except Exception:
                continue
            if not button_box or not track_box:
                continue
            if button_box["width"] <= 0 or track_box["width"] <= 0:
                continue
            button_center = button_box["x"] + button_box["width"] / 2
            track_end = track_box["x"] + track_box["width"] - button_box["width"] / 2
            distance = track_end - button_center
            if distance <= 2:
                continue
            return SliderTarget(
                frame=frame,
                button=button,
                track=track,
                distance=distance,
                vertical_span=max(0.0, track_box["height"]),
                instruction=await _instruction_text(frame),
            )
        return None

    async def _drag(self, page: Any, target: SliderTarget, rng: random.Random) -> None:
        button_box = await target.button.bounding_box()
        if not button_box:
            raise RuntimeError("滑块元素不可见")
        start_x = button_box["x"] + button_box["width"] / 2
        start_y = button_box["y"] + button_box["height"] / 2
        track = human_slider_track(target.distance, target.vertical_span, rng=rng)
        if not track:
            raise RuntimeError("生成的滑动轨迹为空")

        # 先靠近，再精准落到滑块上，避免光标瞬移。
        await page.mouse.move(
            start_x - rng.uniform(18, 42),
            start_y + rng.uniform(-12, 12),
            steps=rng.randint(4, 8),
        )
        await asyncio.sleep(rng.uniform(0.08, 0.18))
        await page.mouse.move(start_x, start_y, steps=rng.randint(3, 6))
        await asyncio.sleep(rng.uniform(0.08, 0.18))
        await page.mouse.down()
        await asyncio.sleep(rng.uniform(0.06, 0.14))
        for dx, dy, delay in track:
            await page.mouse.move(start_x + dx, start_y + dy)
            if delay > 0:
                await asyncio.sleep(delay)
        await asyncio.sleep(rng.uniform(0.04, 0.10))
        await page.mouse.up()
        # 阿里 nc 的部分场景需要松手后再收到一次 click 才确认拖动结果。
        # 这是页面内合成事件，不额外移动鼠标；失败时会被吞掉，不影响人工兜底。
        try:
            final_dx, final_dy, _ = track[-1]
            await target.button.evaluate(
                """(el, point) => {
                    el.dispatchEvent(new MouseEvent('click', {
                        bubbles: true, cancelable: true, view: window,
                        clientX: point.x, clientY: point.y, button: 0,
                    }));
                }""",
                {"x": start_x + final_dx, "y": start_y + final_dy},
            )
        except Exception:
            logger.debug("补发滑块确认 click 失败", exc_info=True)

    async def _observe(
        self,
        page: Any,
        should_stop: StopCallback,
        is_complete: CompleteCallback,
    ) -> Literal["solved", "failed", "stopped"]:
        deadline = time.monotonic() + 2.4
        confirmed_gone_at: float | None = None
        while time.monotonic() < deadline:
            if should_stop():
                return "stopped"
            if is_complete():
                return "solved"
            if not await self._has_visible_slider(page):
                if confirmed_gone_at is None:
                    confirmed_gone_at = time.monotonic()
                elif time.monotonic() - confirmed_gone_at >= 0.5:
                    return "solved"
            else:
                confirmed_gone_at = None
            if await self._failure_visible(page):
                return "failed"
            await asyncio.sleep(0.2)
        if is_complete():
            return "solved"
        return "failed"

    async def _has_visible_slider(self, page: Any) -> bool:
        for frame in _iter_frames(page):
            if await _first_visible(frame, BUTTON_SELECTORS) is not None:
                return True
        return False

    async def _failure_visible(self, page: Any) -> bool:
        for frame in _iter_frames(page):
            text = await _container_text(frame)
            if text and any(marker in text for marker in FAILURE_MARKERS):
                return True
        return False

    async def _recover(self, page: Any) -> bool:
        """点击滑块自带的刷新/重试控件并等待按钮回到轨道起点。"""

        clicked = False
        for frame in _iter_frames(page):
            for selector in REFRESH_SELECTORS:
                locator = frame.locator(selector).first
                try:
                    if await locator.count() and await locator.is_visible():
                        await locator.click(timeout=1500)
                        clicked = True
                        break
                except Exception:
                    continue
            if clicked:
                break

        if not clicked:
            for frame in _iter_frames(page):
                locator = frame.get_by_text("点击框体重试", exact=False).first
                try:
                    if await locator.count() and await locator.is_visible():
                        await locator.click(timeout=1500)
                        clicked = True
                        break
                except Exception:
                    continue
        if not clicked:
            return False

        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            await asyncio.sleep(0.25)
            for frame in _iter_frames(page):
                button = await _first_visible(frame, BUTTON_SELECTORS)
                if button is None:
                    continue
                track = await _first_visible(frame, TRACK_SELECTORS)
                if track is None:
                    continue
                try:
                    button_box = await button.bounding_box()
                    track_box = await track.bounding_box()
                except Exception:
                    continue
                if button_box and track_box and abs(button_box["x"] - track_box["x"]) <= 4.0:
                    return True
        return False


def _iter_frames(page: Any) -> list[Any]:
    frames: list[Any] = []
    for frame in page.frames:
        try:
            if frame.is_detached():
                continue
        except Exception:
            continue
        frames.append(frame)
    return frames


async def _first_visible(frame: Any, selectors: tuple[str, ...]) -> Any | None:
    for selector in selectors:
        locator = frame.locator(selector).first
        try:
            if await locator.count() and await locator.is_visible():
                return locator
        except Exception:
            continue
    return None


async def _instruction_text(frame: Any) -> str:
    for selector in INSTRUCTION_SELECTORS:
        locator = frame.locator(selector).first
        try:
            if await locator.count() and await locator.is_visible():
                text = await locator.inner_text(timeout=500)
                if text.strip():
                    return text.strip()
        except Exception:
            continue
    return ""


async def _container_text(frame: Any) -> str:
    for selector in CONTAINER_SELECTORS:
        locator = frame.locator(selector).first
        try:
            if await locator.count() and await locator.is_visible():
                text = await locator.inner_text(timeout=500)
                if text:
                    return text
        except Exception:
            continue
    return ""


def _looks_like_puzzle(instruction: str) -> bool:
    lowered = instruction.lower()
    return any(marker in lowered for marker in PUZZLE_MARKERS)
