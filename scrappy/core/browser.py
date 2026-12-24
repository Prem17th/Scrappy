from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

SESSIONS_DIR = Path(__file__).resolve().parent.parent / "sessions"


def session_path(platform_id: str) -> Path:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    return SESSIONS_DIR / f"{platform_id}.json"


async def capture_auth_session(platform_id: str, url: str) -> Path:
    """Open a visible Patchright browser so the user can log in and persist storage_state."""
    from patchright.async_api import async_playwright

    target = session_path(platform_id)
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(url, wait_until="domcontentloaded")
        input(f"Log in to {platform_id} in the browser, then press Enter to save session...")
        await context.storage_state(path=str(target))
        await browser.close()
    return target


async def fetch_with_stealth(
    url: str,
    platform_id: str | None = None,
    headless: bool = True,
    wait_ms: int = 3500,
    xhr_filter: Callable[[str], bool] | None = None,
) -> tuple[str, list[Any]]:
    """Render a page with Patchright stealth browser and optionally capture XHR JSON payloads."""
    from patchright.async_api import async_playwright

    captured: list[Any] = []
    storage = str(session_path(platform_id)) if platform_id and session_path(platform_id).exists() else None

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        ctx_kwargs: dict[str, Any] = {"locale": "en-IN", "timezone_id": "Asia/Kolkata"}
        if storage:
            ctx_kwargs["storage_state"] = storage
        context = await browser.new_context(**ctx_kwargs)
        page = await context.new_page()

        async def _on_response(response):
            if xhr_filter is None or not xhr_filter(response.url):
                return
            try:
                ct = response.headers.get("content-type", "")
                if "json" in ct:
                    captured.append(await response.json())
            except Exception:
                pass

        if xhr_filter is not None:
            page.on("response", _on_response)

        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(wait_ms)

        # Progressive scroll + click Load More / Show More / Next up to 5 times
        for _ in range(5):
            await page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
            await page.wait_for_timeout(1200)
            clicked = False
            for label in ("Load More", "Show More", "View More", "Next"):
                try:
                    btn = page.get_by_role("button", name=label)
                    if await btn.count() > 0 and await btn.first.is_visible():
                        await btn.first.click(timeout=2000)
                        await page.wait_for_timeout(1500)
                        clicked = True
                        break
                except Exception:
                    pass
            if not clicked:
                break

        html = await page.content()
        await browser.close()
    return html, captured
