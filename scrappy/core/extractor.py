from __future__ import annotations

import html
import json
import re
from datetime import date
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "qwen3.5:4b"

_JUNK_TITLE_RE = re.compile(
    r"(404|not found|checking your browser|find events|create feeds|view feeds|"
    r"create events|view events|events \(events\)|2026 season schedule|"
    r"the product folks \| home|learn more|know more|^register now$|"
    r"\b(?:cancelled|canceled|postponed)\b|"
    r"^(?:chennai|goa|guwahati|chandigarh|new delhi|delhi|events)$)",
    re.IGNORECASE,
)
_NON_BLR_CITIES = (
    "pune", "chennai", "kolkata", "delhi", "jaipur", "hyderabad", "goa",
    "mumbai", "thailand", "kerala", "hamirpur", "patiala", "worcester",
    "punjab", "west bengal", "madhya pradesh", "tamil nadu", "ahmedabad", "gujarat",
    "surat", "raipur", "bhagalpur", "bhubaneswar",
)


def clean_title(text: str, max_len: int = 100) -> str:
    """Collapse whitespace, unescape HTML entities, and cleanly truncate overly long titles."""
    t = re.sub(r"\s+", " ", html.unescape(str(text or ""))).strip()
    if len(t) > 160:
        return ""
    if len(t) > max_len:
        t = t[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return t


def is_junk_title(title: str) -> bool:
    t = title.strip()
    return not t or len(t) > 160 or bool(_JUNK_TITLE_RE.search(t))


def clean_venue(raw: Any) -> str:
    """Convert Place dicts/lists (or stringified dicts) into a clean venue string."""
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and str(item.get("@type", "")).lower() != "virtuallocation":
                return clean_venue(item)
        return clean_venue(raw[0]) if raw else ""
    if isinstance(raw, dict):
        name = str(raw.get("name") or "").strip()
        addr = raw.get("address")
        street = str(addr.get("streetAddress") or "").strip() if isinstance(addr, dict) else str(addr or "").strip()
        return ", ".join(x for x in (name, street) if x)
    text = html.unescape(str(raw or "")).strip()
    if text.startswith(("{", "[")):
        try:
            import ast
            return clean_venue(ast.literal_eval(text))
        except Exception:
            pass
    return text


def normalize_date_str(raw: str) -> str:
    """Fix malformed timezone offsets (+5.5:00 -> +05:30) and zero-pad YYYY-M-D."""
    s = re.sub(r"\+5\.5:00$", "+05:30", str(raw or "").strip())
    return re.sub(
        r"\b(\d{4})-(\d{1,2})-(\d{1,2})(?=T|\s|$)",
        lambda m: f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}",
        s,
    )


def is_upcoming_event(event: dict, today: str | None = None) -> bool:
    cutoff = today or date.today().isoformat()
    start = normalize_date_str(str(event.get("start_date") or ""))[:10]
    end = normalize_date_str(str(event.get("end_date") or ""))[:10]
    if start and len(start) == 10 and start[4] == "-" and start < cutoff:
        return bool(end and len(end) == 10 and end[4] == "-" and end >= cutoff)
    if not start:
        hint = f"{event.get('title', '')} {event.get('canonical_url', '')}"
        m = re.search(r"\b(202[0-5])\b", hint)
        if m:
            return False
    return True


_ONLINE_RE = re.compile(
    r"\b(online|virtual|remote|hybrid|zoom|google meet|microsoft teams|streamyard|webinar|livestream|live stream)\b",
    re.IGNORECASE,
)
_BLR_LOCALITIES = (
    "bengaluru", "bangalore", "blr", "koramangala", "indiranagar", "hsr",
    "whitefield", "jp nagar", "jayanagar", "bellandur", "hebbal", "ub city",
    "cubbon", "palace grounds", "biec", "mg road", "yelahanka",
    "electronic city", "marathahalli", "sarjapur", "brigade road",
    "church street", "sadashivanagar", "malleshwaram", "rajajinagar",
    "ulsoor", "domlur", "kalyan nagar", "banashankari", "btm", "hebbal",
)


def is_in_person_bengaluru(event: dict) -> bool:
    """Strict global filter: upcoming in-person Bengaluru/Bangalore events only."""
    loc_type = str(event.get("location_type") or "").lower()
    venue = str(event.get("venue") or "").lower()
    title = str(event.get("title") or "").lower()
    desc = str(event.get("description") or "").lower()
    url = str(event.get("canonical_url") or "").lower()
    haystack = f"{venue} {title} {url}"

    # Reject explicitly online/virtual/remote events
    if loc_type in ("online", "virtual", "remote"):
        return False
    if _ONLINE_RE.search(f"{venue} {title}"):
        return False
    if _ONLINE_RE.search(desc) and not any(k in venue for k in _BLR_LOCALITIES):
        return False

    # Reject non-Bengaluru cities unless venue explicitly mentions Bengaluru
    if not any(k in venue for k in ("bengaluru", "bangalore", "blr")):
        if any(city in haystack for city in _NON_BLR_CITIES):
            return False

    # Require positive Bengaluru presence in venue, title, or URL
    return any(k in haystack for k in _BLR_LOCALITIES)


def is_bengaluru_relevant(event: dict) -> bool:
    return is_in_person_bengaluru(event)


def _flatten_jsonld(data: Any) -> list[dict]:
    items: list[dict] = []
    if isinstance(data, list):
        for entry in data:
            items.extend(_flatten_jsonld(entry))
    elif isinstance(data, dict):
        if "@graph" in data:
            items.extend(_flatten_jsonld(data["@graph"]))
        elif "itemListElement" in data:
            for el in data["itemListElement"]:
                if isinstance(el, dict):
                    items.extend(_flatten_jsonld(el.get("item", el)))
        else:
            items.append(data)
    return items


def extract_jsonld_events(html: str, base_url: str = "") -> list[dict]:
    """Extract Schema.org Event objects from <script type='application/ld+json'> tags."""
    soup = BeautifulSoup(html, "html.parser")
    events: list[dict] = []
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text()
        if not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for item in _flatten_jsonld(parsed):
            t = item.get("@type", "")
            types = t if isinstance(t, list) else [t]
            if not any("Event" in str(x) for x in types):
                continue
            loc = item.get("location") or {}
            venue = clean_venue(loc)
            offers = item.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            price = str(offers.get("price", "")) if isinstance(offers, dict) else ""
            image = item.get("image", "")
            if isinstance(image, list):
                image = image[0] if image else ""
            elif isinstance(image, dict):
                image = image.get("url", "")
            url = item.get("url") or base_url
            events.append(
                {
                    "title": str(item.get("name", "")).strip(),
                    "description": str(item.get("description", "")).strip()[:500],
                    "start_date": normalize_date_str(str(item.get("startDate", ""))),
                    "end_date": normalize_date_str(str(item.get("endDate", ""))),
                    "venue": venue,
                    "price": price,
                    "canonical_url": urljoin(base_url, url) if base_url else url,
                    "image_url": str(image).strip(),
                }
            )
    return [e for e in events if e["title"] and not is_junk_title(e["title"])]


_EVENT_PATH_HINTS = ("/event", "/events/", "/e/", "/hackathon", "/meetup", "/workshop", "/conference")


def extract_opengraph(html: str, base_url: str = "") -> dict | None:
    """Fallback OpenGraph metadata extractor for single-event pages only."""
    soup = BeautifulSoup(html, "html.parser")
    meta = {
        m.get("property", "").lower(): m.get("content", "").strip()
        for m in soup.find_all("meta")
        if m.get("property", "").lower().startswith(("og:", "event:"))
    }
    url = meta.get("og:url") or base_url
    start_date = meta.get("event:start_time") or meta.get("og:start_time") or ""
    if not start_date:
        return None
    title = meta.get("og:title") or (soup.title.string.strip() if soup.title and soup.title.string else "")
    if not title or is_junk_title(title):
        return None
    return {
        "title": title,
        "description": meta.get("og:description", "")[:500],
        "start_date": start_date,
        "end_date": meta.get("event:end_time") or "",
        "venue": "",
        "price": "",
        "canonical_url": url,
        "image_url": meta.get("og:image", ""),
    }


async def extract_with_ollama(html: str, url: str = "") -> list[dict]:
    """Optional local Ollama (qwen3.5:4b) fallback extractor when JSON-LD/OG yield nothing."""
    from core.http_client import HttpClient

    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)[:6000]
    prompt = (
        "Extract upcoming Bengaluru events from the text below as a JSON array. "
        "Each object must have keys: title, start_date, venue, price, category. "
        "Return ONLY valid JSON array.\n\n"
        f"{text}"
    )
    try:
        async with HttpClient(timeout=45, max_retries=1) as client:
            data = await client.post_json(
                OLLAMA_URL,
                json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False, "format": "json"},
            )
        parsed = json.loads(data.get("response", "[]"))
        rows = parsed if isinstance(parsed, list) else parsed.get("events", [])
        return [
            {
                "title": str(r.get("title", "")).strip(),
                "description": "",
                "start_date": str(r.get("start_date", "")).strip(),
                "end_date": "",
                "venue": str(r.get("venue", "")).strip(),
                "price": str(r.get("price", "")).strip(),
                "category": str(r.get("category", "general")).strip().lower(),
                "canonical_url": url,
                "image_url": "",
            }
            for r in rows
            if isinstance(r, dict) and r.get("title")
        ]
    except Exception:
        return []
