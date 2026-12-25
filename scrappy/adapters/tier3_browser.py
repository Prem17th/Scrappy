from __future__ import annotations

import asyncio
import subprocess
import sys
from typing import Any
from urllib.parse import urljoin

from adapters.base import BaseAdapter
from core.browser import session_path
from core.extractor import extract_jsonld_events, is_junk_title


def _walk_xhr_events(payload: Any, depth: int = 0) -> list[dict]:
    """Best-effort extraction of event-like dicts from intercepted XHR JSON payloads."""
    if depth > 6:
        return []
    found: list[dict] = []
    if isinstance(payload, list):
        for item in payload:
            found.extend(_walk_xhr_events(item, depth + 1))
    elif isinstance(payload, dict):
        title = payload.get("EventTitle") or payload.get("name") or payload.get("title")
        url = payload.get("EventUrl") or payload.get("url") or payload.get("canonical_url")
        if isinstance(title, str) and title.strip() and (url or payload.get("startDate") or payload.get("start_date")):
            found.append(
                {
                    "title": title.strip(),
                    "description": str(payload.get("description") or payload.get("EventSynopsis") or ""),
                    "start_date": str(payload.get("startDate") or payload.get("start_date") or payload.get("EventStartDate") or ""),
                    "end_date": str(payload.get("endDate") or payload.get("end_date") or ""),
                    "venue": str(payload.get("venue") or payload.get("VenueName") or ""),
                    "price": str(payload.get("price") or payload.get("MinPrice") or ""),
                    "canonical_url": str(url or ""),
                    "image_url": str(payload.get("image") or payload.get("image_url") or payload.get("EventImage") or ""),
                }
            )
        else:
            for v in payload.values():
                if isinstance(v, (dict, list)):
                    found.extend(_walk_xhr_events(v, depth + 1))
    return found


async def _scrape_page_in_browser(browser, adapter: Tier3BrowserAdapter) -> list[dict]:
    """Scrape one Tier 3 platform in an isolated context with dynamic scroll/click + XHR capture."""
    captured: list[Any] = []
    storage = str(session_path(adapter.platform_id)) if session_path(adapter.platform_id).exists() else None
    ctx_kwargs: dict[str, Any] = {"locale": "en-IN", "timezone_id": "Asia/Kolkata"}
    if storage:
        ctx_kwargs["storage_state"] = storage

    context = await browser.new_context(**ctx_kwargs)
    try:
        page = await context.new_page()

        async def _on_response(response):
            if not any(h in response.url.lower() for h in Tier3BrowserAdapter.XHR_HINTS):
                return
            try:
                if "json" in response.headers.get("content-type", ""):
                    captured.append(await response.json())
            except Exception:
                pass

        page.on("response", _on_response)
        await page.goto(adapter.url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2500)

        # Dynamic scroll + click loop: stop after 3 stagnant passes (cap: 40, timeout: 60s)
        async def _scroll_loop():
            stagnant = 0
            prev_height = await page.evaluate("document.body.scrollHeight")
            prev_xhr = len(captured)
            for _ in range(40):
                await page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
                await page.wait_for_timeout(900)
                for label in ("Load More", "Show More", "View More", "Next"):
                    try:
                        btn = page.get_by_role("button", name=label)
                        if await btn.count() > 0 and await btn.first.is_visible():
                            await btn.first.click(timeout=1500)
                            await page.wait_for_timeout(1100)
                            break
                    except Exception:
                        pass
                cur_height = await page.evaluate("document.body.scrollHeight")
                cur_xhr = len(captured)
                if cur_height <= prev_height and cur_xhr <= prev_xhr:
                    stagnant += 1
                    if stagnant >= 3:
                        break
                else:
                    stagnant = 0
                    prev_height, prev_xhr = cur_height, cur_xhr

        try:
            await asyncio.wait_for(_scroll_loop(), timeout=60)
        except asyncio.TimeoutError:
            pass

        html = await page.content()
    finally:
        await context.close()

    events = extract_jsonld_events(html, adapter.url)
    for payload in captured:
        events.extend(_walk_xhr_events(payload))

    dedup: dict[str, dict] = {}
    for e in events:
        title = str(e.get("title") or "").strip()
        if not title or is_junk_title(title):
            continue
        if e.get("canonical_url"):
            e["canonical_url"] = urljoin(adapter.url, str(e["canonical_url"]))
        key = str(e.get("canonical_url") or title)
        dedup.setdefault(key, e)
    return [adapter.normalize(e) for e in dedup.values()]


async def fetch_tier3_batch(platforms: list[dict], concurrency: int = 3, per_site_timeout: int = 90) -> dict[str, list[dict]]:
    """Reuse a single Patchright Chromium instance with up to `concurrency` isolated contexts."""
    from patchright.async_api import async_playwright

    sem = asyncio.Semaphore(concurrency)
    results: dict[str, list[dict]] = {}

    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(headless=True)
        except Exception as exc:
            msg = str(exc)
            if "Executable doesn't exist" not in msg and "patchright install" not in msg:
                print(f"[Tier 3] Skipped — run: python -m patchright install chromium", flush=True)
                return {pl["id"]: [] for pl in platforms}
            print("[Tier 3] Chromium browser not found. Attempting one-time install...", flush=True)
            subprocess.run([sys.executable, "-m", "patchright", "install", "chromium"], check=False)
            try:
                browser = await p.chromium.launch(headless=True)
            except Exception:
                print("[Tier 3] Skipped — run: python -m patchright install chromium", flush=True)
                return {pl["id"]: [] for pl in platforms}
        try:
            async def _worker(plat: dict):
                ad = Tier3BrowserAdapter(plat)
                async with sem:
                    try:
                        items = await asyncio.wait_for(
                            _scrape_page_in_browser(browser, ad),
                            timeout=per_site_timeout,
                        )
                        results[ad.platform_id] = items
                    except Exception:
                        results[ad.platform_id] = []

            await asyncio.gather(*(_worker(pl) for pl in platforms))
        finally:
            await browser.close()
    return results


class Tier3BrowserAdapter(BaseAdapter):
    """Stealth Patchright browser adapter with dynamic scroll + XHR JSON interception."""

    XHR_HINTS = ("event", "search", "explore", "listing", "api")

    async def fetch(self) -> list[dict]:
        batch = await fetch_tier3_batch([self.platform], concurrency=1, per_site_timeout=90)
        return batch.get(self.platform_id, [])
