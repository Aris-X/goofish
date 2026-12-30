from __future__ import annotations

import asyncio
import random

import pytest

from xianyu_crawler.captcha import SliderCaptchaSolver, human_slider_track
from xianyu_crawler.config import configure_browser_path

SLIDER_HTML = """
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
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
    #nc_1_failure, #nc_1_refresh1 { display: none; margin-top: 8px; }
  </style>
</head>
<body>
  <div id="nc_1_wrapper">
    <div id="nc_1_n1t">
      <span id="nc_1__scale_text">请按住滑块，拖动到最右边</span>
      <span id="nc_1_n1z"></span>
    </div>
    <span id="nc_1_failure">验证失败，点击框体重试</span>
    <button id="nc_1_refresh1" type="button">重试</button>
  </div>
  <script>
    (() => {
      const track = document.getElementById("nc_1_n1t");
      const button = document.getElementById("nc_1_n1z");
      const wrapper = document.getElementById("nc_1_wrapper");
      let dragging = false;
      let startX = 0;
      let current = 0;
      let failedOnce = false;
      const failure = document.getElementById("nc_1_failure");
      const refresh = document.getElementById("nc_1_refresh1");
      const max = () => track.clientWidth - button.clientWidth;
      refresh.addEventListener("click", () => {
        failure.style.display = "none";
        refresh.style.display = "none";
        current = 0;
        button.style.left = "0px";
      });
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
          if (window.__failFirst && !failedOnce) {
            failedOnce = true;
            failure.style.display = "block";
            refresh.style.display = "block";
            current = 0;
            button.style.left = "0px";
          } else {
            wrapper.style.display = "none";
            window.__slider_solved = true;
          }
        } else {
          current = 0;
          button.style.left = "0px";
        }
      });
    })();
  </script>
</body>
</html>
"""


def test_human_slider_track_is_continuous_and_overshoots() -> None:
    trajectory = human_slider_track(280, 40, rng=random.Random(7))

    assert len(trajectory) >= 20
    assert all(delay > 0 for _, _, delay in trajectory)
    assert max(delay for _, _, delay in trajectory) <= 0.0151
    assert 0.60 <= sum(delay for _, _, delay in trajectory) <= 1.10
    assert trajectory[-1][0] > 280
    assert trajectory[-1][0] < 320
    assert all(right[0] >= left[0] - 0.01 for left, right in zip(trajectory, trajectory[1:]))
    assert abs(trajectory[-1][1]) < 2


async def _load_slider_in_frame(page) -> None:
    await page.set_content("<iframe id='captcha' width='420' height='180' style='border:0'></iframe>")
    await page.evaluate(
        "(html) => { const frame = document.getElementById('captcha'); frame.srcdoc = html; }",
        SLIDER_HTML,
    )
    await page.wait_for_function(
        "() => document.getElementById('captcha').contentDocument?.getElementById('nc_1_n1z')"
    )


async def _solve(page):
    solver = SliderCaptchaSolver(max_attempts=2)
    result = await solver.solve(
        page,
        should_stop=lambda: False,
        is_complete=lambda: False,
        timeout=10,
    )
    assert result.state == "solved", result.message
    return result


@pytest.mark.parametrize("in_frame", [False, True])
def test_slider_solver_drags_to_end(in_frame: bool) -> None:
    configure_browser_path()

    async def scenario():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            try:
                browser = await playwright.chromium.launch(headless=True)
            except Exception as exc:  # noqa: BLE001 - Chromium 不可用时跳过
                pytest.skip(f"Chromium 不可用：{exc}")
            try:
                page = await browser.new_page(viewport={"width": 1000, "height": 700})
                if in_frame:
                    await _load_slider_in_frame(page)
                else:
                    await page.set_content(SLIDER_HTML)
                await _solve(page)
                if in_frame:
                    frame_obj = page.frames[1]
                    assert await frame_obj.evaluate("() => window.__slider_solved") is True
                else:
                    assert await page.evaluate("() => window.__slider_solved") is True
            finally:
                await browser.close()

    asyncio.run(scenario())


def test_slider_solver_retries_after_failed_drag() -> None:
    configure_browser_path()

    async def scenario():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            try:
                browser = await playwright.chromium.launch(headless=True)
            except Exception as exc:  # noqa: BLE001 - Chromium 不可用时跳过
                pytest.skip(f"Chromium 不可用：{exc}")
            try:
                page = await browser.new_page(viewport={"width": 1000, "height": 700})
                await page.set_content(SLIDER_HTML)
                await page.evaluate("() => { window.__failFirst = true; }")
                result = await _solve(page)
                assert result.attempts == 2
                assert await page.evaluate("() => window.__slider_solved") is True
            finally:
                await browser.close()

    asyncio.run(scenario())
