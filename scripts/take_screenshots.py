"""Take README screenshots of the Streamlit dashboard with Playwright.

Starts the app on http://localhost:8501 if it is not already running, waits for it to
finish rendering, and saves full-page PNGs (device scale factor 2) to docs/screenshots/.
Fails if Streamlit shows an exception, or if the ops.melbourne view mentions another
location.

Usage (repo root, venv active, dev requirements installed):
    $env:PLAYWRIGHT_BROWSERS_PATH = "D:\\ms-playwright"   # only if the browser is not in the default place
    python scripts/take_screenshots.py
"""

from __future__ import annotations

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"
URL = "http://localhost:8501/"
HEALTH = "http://localhost:8501/_stcore/health"
DESKTOP = {"width": 1400, "height": 1000}
MOBILE = {"width": 390, "height": 844}
FORBIDDEN_FOR_MELBOURNE = ["Brisbane", "Amazon"]


class ScreenshotError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- app server


def app_is_up() -> bool:
    try:
        with urllib.request.urlopen(HEALTH, timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def start_app() -> subprocess.Popen:
    process = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "dashboard/app.py",
         "--server.headless", "true", "--server.port", "8501",
         "--browser.gatherUsageStats", "false",
         # Hide developer chrome (Deploy button, dev menu) in README screenshots.
         "--client.toolbarMode", "minimal"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(60):
        if app_is_up():
            return process
        if process.poll() is not None:
            raise ScreenshotError("Streamlit exited while starting; run it by hand to see why.")
        time.sleep(1)
    process.terminate()
    raise ScreenshotError("Streamlit did not start on :8501 within 60 seconds.")


# ----------------------------------------------------------------------------- page helpers


CHART = '[data-testid="stVegaLiteChart"] svg, [data-testid="stVegaLiteChart"] canvas'
TABLE = '[data-testid="stDataFrame"]'


def wait_rendered(page: Page, content: str = CHART) -> None:
    """Wait until the script has finished running and the expected content (a chart by
    default, a table for tabs without charts) is visible."""
    page.wait_for_function(
        "(sel) => [...document.querySelectorAll(sel)]"
        ".some(e => e.getBoundingClientRect().width > 0)",
        arg=content,
        timeout=60_000,
    )
    # Streamlit shows the status widget ("Running...") while the script runs.
    page.wait_for_function(
        "() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=60_000)
    page.wait_for_timeout(1500)  # let charts finish their layout
    dismiss_popups(page)
    assert_no_exception(page)


def dismiss_popups(page: Page) -> None:
    """Close Streamlit's developer notices (e.g. "Help agents write better apps"), which
    would otherwise cover the page title in the screenshots."""
    for name in ["Don't show again", "Close"]:
        buttons = page.get_by_role("button", name=name, exact=True)
        for i in range(buttons.count()):
            if buttons.nth(i).is_visible():
                buttons.nth(i).click()
                page.wait_for_timeout(300)


def assert_no_exception(page: Page) -> None:
    count = page.locator('[data-testid="stException"]').count()
    if count:
        text = page.locator('[data-testid="stException"]').first.inner_text()
        raise ScreenshotError(f"Streamlit exception on the page:\n{text}")


def choose_user(page: Page, user: str) -> None:
    page.locator('[data-testid="stSelectbox"]').filter(has_text="Demo user").click()
    page.get_by_role("option", name=user, exact=True).click()
    wait_rendered(page)


def open_tab(page: Page, name: str, content: str = CHART) -> None:
    page.get_by_role("tab", name=name).click()
    wait_rendered(page, content)


def full_page_screenshot(page: Page, path: Path, viewport: dict) -> None:
    """Full-page capture. Streamlit scrolls inside its own container, so Playwright's
    full_page alone would stop at the viewport; grow the viewport to the content height
    first, then capture, then restore it."""
    height = page.evaluate(
        "() => Math.max(document.documentElement.scrollHeight,"
        " ...[...document.querySelectorAll('[data-testid=\"stMain\"],"
        " [data-testid=\"stAppViewContainer\"]')].map(e => e.scrollHeight))")
    page.set_viewport_size({"width": viewport["width"], "height": max(viewport["height"], height)})
    page.wait_for_timeout(800)
    dismiss_popups(page)
    assert_no_exception(page)
    page.screenshot(path=str(path), full_page=True)
    page.set_viewport_size(viewport)


# ----------------------------------------------------------------------------- shots


def new_page(browser, viewport: dict) -> Page:
    context = browser.new_context(viewport=viewport, device_scale_factor=2)
    page = context.new_page()
    page.goto(URL)
    wait_rendered(page)
    return page


def take_all(browser) -> list[Path]:
    OUT.mkdir(parents=True, exist_ok=True)
    saved = []

    page = new_page(browser, DESKTOP)  # founder is the first (default) demo user
    full_page_screenshot(page, OUT / "01_overview_founder.png", DESKTOP)
    saved.append(OUT / "01_overview_founder.png")

    open_tab(page, "Reconciliation", content=TABLE)
    full_page_screenshot(page, OUT / "03_reconciliation.png", DESKTOP)
    saved.append(OUT / "03_reconciliation.png")

    open_tab(page, "Products")
    full_page_screenshot(page, OUT / "04_products.png", DESKTOP)
    saved.append(OUT / "04_products.png")
    page.context.close()

    page = new_page(browser, DESKTOP)
    choose_user(page, "ops.melbourne")
    # textContent includes hidden tab panels, so this covers Products as well.
    text = page.evaluate("() => document.body.textContent")
    leaked = [word for word in FORBIDDEN_FOR_MELBOURNE if word in text]
    if leaked:
        raise ScreenshotError(f"ops.melbourne page mentions other locations: {leaked}")
    print(f"ops.melbourne page text: no {' / '.join(FORBIDDEN_FOR_MELBOURNE)} found")
    full_page_screenshot(page, OUT / "02_overview_ops_melbourne.png", DESKTOP)
    saved.append(OUT / "02_overview_ops_melbourne.png")
    page.context.close()

    page = new_page(browser, MOBILE)
    full_page_screenshot(page, OUT / "05_mobile.png", MOBILE)
    saved.append(OUT / "05_mobile.png")
    page.context.close()
    return saved


def main() -> int:
    started = None
    if not app_is_up():
        print("Starting Streamlit on :8501 ...")
        started = start_app()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                saved = take_all(browser)
            finally:
                browser.close()
    except ScreenshotError as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    finally:
        if started is not None:
            started.terminate()
            started.wait(timeout=15)
    for path in sorted(saved):
        print(f"{path.relative_to(ROOT)}  {path.stat().st_size / 1024:,.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
