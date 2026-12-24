from __future__ import annotations

from urllib.parse import urljoin

from bs4 import BeautifulSoup

from adapters.base import BaseAdapter
from core.extractor import extract_jsonld_events, extract_opengraph, extract_with_ollama
from core.http_client import HttpClient


def _find_next_url(html: str, current_url: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    rel_next = soup.find("a", rel=lambda v: v and "next" in (v if isinstance(v, list) else [v]))
    if rel_next and rel_next.get("href"):
        return urljoin(current_url, rel_next["href"])
    for a in soup.find_all("a", href=True):
        if a.get_text(strip=True).lower() in ("next", "next >", "next »", "›", "»"):
            return urljoin(current_url, a["href"])
    return None


class Tier2HtmlAdapter(BaseAdapter):
    """Paginated JSON-LD / OpenGraph / Ollama fallback adapter for Tier 2 HTML listing sites."""

    max_pages: int = 5

    def __init__(self, platform: dict, use_ollama_fallback: bool = False):
        super().__init__(platform)
        self.use_ollama_fallback = use_ollama_fallback

    async def fetch(self) -> list[dict]:
        seen_urls: set[str] = set()
        results: list[dict] = []
        next_url: str | None = self.url

        async with HttpClient() as client:
            for _ in range(self.max_pages):
                if not next_url or next_url in seen_urls:
                    break
                seen_urls.add(next_url)
                try:
                    html = await client.get_text(next_url)
                except Exception:
                    break
                events = extract_jsonld_events(html, next_url)
                if not events and len(seen_urls) == 1:
                    og = extract_opengraph(html, next_url)
                    if og:
                        events = [og]
                if not events and len(seen_urls) == 1 and self.use_ollama_fallback:
                    events = await extract_with_ollama(html, next_url)
                results.extend(events)
                next_url = _find_next_url(html, next_url)

        dedup_by_url: dict[str, dict] = {}
        for e in results:
            if not e.get("title"):
                continue
            key = str(e.get("canonical_url") or e["title"])
            dedup_by_url.setdefault(key, e)
        return [self.normalize(e) for e in dedup_by_url.values()]
