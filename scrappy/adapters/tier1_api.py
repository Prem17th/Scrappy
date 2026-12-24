from __future__ import annotations

import asyncio
import random
import re
from collections import Counter
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from adapters.base import BaseAdapter
from core.extractor import extract_jsonld_events
from core.http_client import HttpClient

BLR_LAT, BLR_LNG = 12.9716, 77.5946
LUMA_SLUGS = ("bangalore", "tech", "ai", "arts", "climate", "fitness", "food")
BEVY_IDS = {
    "gdg",
    "gdg_bengaluru",
    "gdg_cloud_bengaluru",
    "cncf_bengaluru",
    "atlassian_community_bengaluru",
    "elastic_user_group_bengaluru",
}


class Tier1ApiAdapter(BaseAdapter):
    """Paginated async API / JSON adapters for Luma, Devfolio, Unstop, Bevy, FOSS United, and HasGeek."""

    max_pages: int = 15

    async def fetch(self) -> list[dict]:
        async with HttpClient() as client:
            if self.platform_id == "luma":
                return await self._fetch_luma(client)
            if self.platform_id == "devfolio":
                return await self._fetch_devfolio(client)
            if self.platform_id == "unstop":
                return await self._fetch_unstop(client)
            if self.platform_id in BEVY_IDS:
                return await self._fetch_bevy(client)
            if self.platform_id == "foss_united_bengaluru":
                return await self._fetch_foss_united(client)
            if self.platform_id == "hasgeek":
                return await self._fetch_hasgeek(client)
            html = await client.get_text(self.url)
            return [self.normalize(e) for e in extract_jsonld_events(html, self.url)]

    async def _fetch_luma(self, client: HttpClient) -> list[dict]:
        seen: set[str] = set()
        out: list[dict] = []
        for slug in LUMA_SLUGS:
            cursor: str | None = None
            for _ in range(self.max_pages):
                params: dict[str, Any] = {
                    "slug": slug,
                    "pagination_limit": 50,
                    "geo_latitude": BLR_LAT,
                    "geo_longitude": BLR_LNG,
                }
                if cursor:
                    params["pagination_cursor"] = cursor
                try:
                    data = await client.get_json(
                        "https://api.lu.ma/discover/get-paginated-events",
                        params=params,
                    )
                except Exception:
                    break
                entries = data.get("entries", []) if isinstance(data, dict) else []
                if not entries:
                    break
                for entry in entries:
                    ev = entry.get("event", entry)
                    api_id = str(ev.get("api_id") or ev.get("url") or "")
                    if not api_id or api_id in seen:
                        continue
                    seen.add(api_id)
                    if not _is_verified_blr_luma(ev):
                        continue
                    geo = ev.get("geo_address_info") or {}
                    loc_type = str(ev.get("location_type") or "").lower()
                    venue = (
                        geo.get("full_address")
                        or geo.get("address")
                        or geo.get("city_state")
                        or geo.get("city")
                        or ""
                    )
                    out.append(
                        self.normalize(
                            {
                                "title": ev.get("name", ""),
                                "description": ev.get("description", ""),
                                "start_date": ev.get("start_at", ""),
                                "end_date": ev.get("end_at", ""),
                                "venue": venue,
                                "location_type": loc_type,
                                "canonical_url": f"https://lu.ma/{ev['url']}" if ev.get("url") else self.url,
                                "image_url": ev.get("cover_url", ""),
                            }
                        )
                    )
                if not data.get("has_more"):
                    break
                cursor = data.get("next_cursor")
                if not cursor:
                    break
        if out:
            return [e for e in out if e["title"]]
        html = await client.get_text(self.url)
        return [self.normalize(e) for e in extract_jsonld_events(html, self.url)]

    async def _fetch_devfolio(self, client: HttpClient) -> list[dict]:
        out: list[dict] = []
        size = 30
        for page in range(self.max_pages):
            try:
                data = await client.post_json(
                    "https://api.devfolio.co/api/search/hackathons",
                    json={"type": "application_open", "from": page * size, "size": size},
                )
            except Exception:
                break
            hits = data.get("hits", {}).get("hits", []) if isinstance(data, dict) else []
            if not hits:
                break
            for h in hits:
                src: dict[str, Any] = h.get("_source", {})
                slug = src.get("slug", "")
                is_online = bool(src.get("is_online"))
                out.append(
                    self.normalize(
                        {
                            "title": src.get("name", ""),
                            "description": src.get("tagline", ""),
                            "start_date": src.get("starts_at", ""),
                            "end_date": src.get("ends_at", ""),
                            "venue": "Online" if is_online else (src.get("location") or ""),
                            "location_type": "online" if is_online else "offline",
                            "canonical_url": f"https://{slug}.devfolio.co/" if slug else self.url,
                            "image_url": src.get("cover_img", ""),
                            "category": "hackathon",
                        }
                    )
                )
            if len(hits) < size:
                break
        if out:
            return [e for e in out if e["title"]]
        html = await client.get_text(self.url)
        return [self.normalize(e) for e in extract_jsonld_events(html, self.url)]

    async def _fetch_unstop(self, client: HttpClient) -> list[dict]:
        out: list[dict] = []
        per_page = 30
        for page in range(1, self.max_pages + 1):
            try:
                data = await client.get_json(
                    "https://unstop.com/api/public/opportunity/search-result",
                    params={
                        "opportunity": "hackathons",
                        "page": page,
                        "per_page": per_page,
                        "oppstatus": "open",
                    },
                )
            except Exception:
                break
            items = data.get("data", {}).get("data", []) if isinstance(data, dict) else []
            if not items:
                break
            for item in items:
                seo = str(item.get("seo_url", "") or "")
                mode = str(item.get("region") or "").lower()
                canonical = seo if seo.startswith("http") else (f"https://unstop.com/{seo.lstrip('/')}" if seo else self.url)
                out.append(
                    self.normalize(
                        {
                            "title": item.get("title", ""),
                            "description": re.sub(r"<[^>]+>", "", str(item.get("details", ""))),
                            "start_date": item.get("start_date", ""),
                            "end_date": item.get("end_date", ""),
                            "venue": str(item.get("address") or item.get("region") or ""),
                            "location_type": "online" if "online" in mode else "offline",
                            "canonical_url": canonical,
                            "image_url": item.get("logoUrl2", ""),
                            "category": "hackathon",
                        }
                    )
                )
            if len(items) < per_page:
                break
        if out:
            return [e for e in out if e["title"]]
        html = await client.get_text(self.url)
        return [self.normalize(e) for e in extract_jsonld_events(html, self.url)]

    async def _fetch_bevy(self, client: HttpClient) -> list[dict]:
        parts = urlsplit(self.url)
        domain = f"{parts.scheme}://{parts.netloc}"
        slug = parts.path.strip("/").split("/")[-1]
        out: list[dict] = []
        try:
            data = await client.get_json(f"{domain}/api/event/", params={"status": "Live"})
            results = data.get("results", []) if isinstance(data, dict) else []
            for ev in results:
                chapter = ev.get("chapter") or {}
                ch_slug = str(chapter.get("slug") or "").lower()
                ch_city = str(chapter.get("city") or ev.get("venue_city") or "").lower()
                if slug and slug not in ch_slug and "bengaluru" not in ch_city and "bangalore" not in ch_city:
                    continue
                is_virtual = bool(ev.get("is_virtual"))
                out.append(
                    self.normalize(
                        {
                            "title": ev.get("title", ""),
                            "description": ev.get("description_short", ""),
                            "start_date": ev.get("start_date", ""),
                            "end_date": ev.get("end_date", ""),
                            "venue": ev.get("venue_name") or ev.get("venue_address") or ev.get("venue_city") or "Bengaluru",
                            "location_type": "online" if is_virtual else "offline",
                            "canonical_url": ev.get("url") or self.url,
                            "image_url": (ev.get("picture") or {}).get("url", "") if isinstance(ev.get("picture"), dict) else "",
                            "category": "tech",
                        }
                    )
                )
        except Exception:
            pass
        if out:
            return [e for e in out if e["title"]]
        html = await client.get_text(self.url)
        return [self.normalize(e) for e in extract_jsonld_events(html, self.url)]

    async def _fetch_foss_united(self, client: HttpClient) -> list[dict]:
        html = await client.get_text(self.url)
        events = extract_jsonld_events(html, self.url)
        if events:
            return [self.normalize(e) for e in events]
        soup = BeautifulSoup(html, "html.parser")
        seen: set[str] = set()
        out: list[dict] = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not ("/c/bengaluru/" in href or "/meetup/" in href or "/hackathon/" in href):
                continue
            title = a.get_text(" ", strip=True)
            full_url = urljoin(self.url, href)
            if not title or len(title) < 5 or full_url in seen:
                continue
            seen.add(full_url)
            ym = re.search(r"\b(202\d[-/]\d{2}(?:[-/]\d{2})?)\b", f"{title} {href}")
            year_only = re.search(r"\b(202\d)\b", f"{title} {href}")
            start_hint = ym.group(1).replace("/", "-") if ym else (f"{year_only.group(1)}-01-01" if year_only and int(year_only.group(1)) < 2026 else "")
            out.append(
                self.normalize(
                    {
                        "title": title,
                        "start_date": start_hint,
                        "venue": "Bengaluru",
                        "location_type": "offline",
                        "canonical_url": full_url,
                        "category": "tech",
                    }
                )
            )
        return out


        return out

    async def _fetch_hasgeek(self, client: HttpClient) -> list[dict]:
        html = await client.get_text(self.url)
        events = extract_jsonld_events(html, self.url)
        if events:
            return [self.normalize(e) for e in events]
        soup = BeautifulSoup(html, "html.parser")
        seen: set[str] = set()
        out: list[dict] = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not re.match(r"^/[a-z0-9-]+/[a-z0-9-]+", href, re.IGNORECASE):
                continue
            heading = a.find(["h2", "h3", "h4", "strong"])
            title = (heading.get_text(" ", strip=True) if heading else a.get_text(" ", strip=True))
            title = re.sub(r"\s+", " ", title).strip()
            title = re.split(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+202\d\b", title)[0].strip()
            full_url = urljoin(self.url, href)
            if not title or len(title) < 8 or len(title) > 120 or full_url in seen:
                continue
            seen.add(full_url)
            out.append(
                self.normalize(
                    {
                        "title": title,
                        "venue": "Bengaluru",
                        "location_type": "offline",
                        "canonical_url": full_url,
                        "category": "tech",
                    }
                )
            )
        return out


_SNOWBALL_STOP = {
    "bengaluru", "bangalore", "india", "event", "events", "meetup", "edition",
    "series", "session", "workshop", "night", "with", "from", "your", "that",
    "this", "into", "over", "live", "free", "open", "house", "club", "city",
    "tech", "startup", "founders", "community", "chapter", "2026", "2027",
}


_FOREIGN_CITY_RE = re.compile(
    r"\b(nyc|new york|austin|chicago|san antonio|bay area|socal|vancouver|"
    r"london|paris|singapore|lima|buenos aires|latam|davos|emea)\b",
    re.IGNORECASE,
)


def _is_verified_blr_luma(ev: dict) -> bool:
    geo = ev.get("geo_address_info") or {}
    coord = ev.get("coordinate") or {}
    lat = coord.get("latitude")
    lng = coord.get("longitude")
    has_blr_coord = (
        isinstance(lat, (int, float))
        and isinstance(lng, (int, float))
        and abs(lat - BLR_LAT) <= 0.5
        and abs(lng - BLR_LNG) <= 0.5
    )
    if has_blr_coord:
        return True
    geo_text = " ".join(
        str(geo.get(k) or "") for k in ("city", "city_state", "full_address", "address", "region")
    ).lower()
    if any(k in geo_text for k in ("bengaluru", "bangalore", "blr")):
        return True
    title = str(ev.get("name") or "")
    if _FOREIGN_CITY_RE.search(title):
        return False
    return bool(re.search(r"\b(bengaluru|bangalore|blr)\b", title, re.IGNORECASE))


async def sweep_luma_keywords(
    keywords: list[str],
    delay: float = 0.4,
    deep: bool = False,
    concurrency: int = 3,
    max_pages_per_kw: int = 5,
) -> list[dict]:
    """Bounded-concurrency, interruptible Luma Discover keyword sweep for Bengaluru."""
    adapter = Tier1ApiAdapter({"id": "luma", "name": "Luma", "url": "https://lu.ma/bangalore", "tier": 1, "category": "tech"})
    seen_ids: set[str] = set()
    collected: list[dict] = []
    seen_kw = {k.lower() for k in keywords}
    queue = list(keywords)
    sem = asyncio.Semaphore(concurrency)
    snowball_counts: Counter[str] = Counter()

    async def _fetch_kw(client: HttpClient, kw: str) -> list[dict]:
        found: list[dict] = []
        cursor: str | None = None
        async with sem:
            for _ in range(max_pages_per_kw):
                params: dict[str, Any] = {
                    "query": kw,
                    "pagination_limit": 50,
                    "geo_latitude": BLR_LAT,
                    "geo_longitude": BLR_LNG,
                }
                if cursor:
                    params["pagination_cursor"] = cursor
                try:
                    data = await client.get_json(
                        "https://api.lu.ma/discover/get-paginated-events",
                        params=params,
                    )
                except Exception:
                    break
                entries = data.get("entries", []) if isinstance(data, dict) else []
                if not entries:
                    break
                for entry in entries:
                    ev = entry.get("event", entry)
                    api_id = str(ev.get("api_id") or ev.get("url") or "")
                    if not api_id:
                        continue
                    if not _is_verified_blr_luma(ev):
                        continue
                    geo = ev.get("geo_address_info") or {}
                    loc_type = str(ev.get("location_type") or "").lower()
                    venue = (
                        geo.get("full_address")
                        or geo.get("address")
                        or geo.get("city_state")
                        or geo.get("city")
                        or ""
                    )
                    item = adapter.normalize(
                        {
                            "title": ev.get("name", ""),
                            "description": ev.get("description", ""),
                            "start_date": ev.get("start_at", ""),
                            "end_date": ev.get("end_at", ""),
                            "venue": venue,
                            "location_type": loc_type,
                            "canonical_url": f"https://lu.ma/{ev['url']}" if ev.get("url") else "https://lu.ma/bangalore",
                            "image_url": ev.get("cover_url", ""),
                        }
                    )
                    item["_api_id"] = api_id
                    if item["title"]:
                        found.append(item)
                if not data.get("has_more"):
                    break
                cursor = data.get("next_cursor")
                if not cursor:
                    break
                if delay > 0:
                    await asyncio.sleep(delay * random.uniform(0.6, 1.3))
        if delay > 0:
            await asyncio.sleep(delay * random.uniform(0.6, 1.3))
        return found

    async with HttpClient() as client:
        idx = 0
        try:
            while idx < len(queue):
                batch = queue[idx : idx + concurrency]
                results = await asyncio.gather(*(_fetch_kw(client, kw) for kw in batch))
                for kw, items in zip(batch, results):
                    idx += 1
                    added = 0
                    for item in items:
                        aid = item.pop("_api_id", "")
                        if aid in seen_ids:
                            continue
                        seen_ids.add(aid)
                        collected.append(item)
                        added += 1
                        if deep:
                            for w in re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", item.get("title", "")):
                                wl = w.lower()
                                if wl not in seen_kw and wl not in _SNOWBALL_STOP:
                                    snowball_counts[wl] += 1
                    print(f"[{idx}/{len(queue)}] '{kw}': +{added} new ({len(collected)} unique total)", flush=True)
                if deep and snowball_counts:
                    for word, cnt in snowball_counts.most_common(10):
                        if cnt >= 2 and word not in seen_kw:
                            seen_kw.add(word)
                            queue.append(word)
                    snowball_counts.clear()
        except (KeyboardInterrupt, asyncio.CancelledError):
            print(f"\nStopped early — cleaning and saving {len(collected)} events found so far...", flush=True)

    return collected
