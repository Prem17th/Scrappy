from __future__ import annotations

from abc import ABC, abstractmethod


class BaseAdapter(ABC):
    """Abstract adapter interface implemented by every extraction tier."""

    def __init__(self, platform: dict):
        self.platform = platform
        self.platform_id: str = platform["id"]
        self.name: str = platform["name"]
        self.url: str = platform["url"]
        self.tier: int = int(platform.get("tier", 1))
        self.category: str = platform.get("category", "general")

    def normalize(self, raw: dict) -> dict:
        return {
            "title": str(raw.get("title", "")).strip(),
            "description": str(raw.get("description", "")).strip()[:500],
            "start_date": str(raw.get("start_date", "")).strip(),
            "end_date": str(raw.get("end_date", "")).strip(),
            "venue": str(raw.get("venue", "")).strip(),
            "city": "Bengaluru",
            "category": str(raw.get("category") or self.category).strip().lower(),
            "price": str(raw.get("price", "")).strip(),
            "canonical_url": str(raw.get("canonical_url") or self.url).strip(),
            "image_url": str(raw.get("image_url", "")).strip(),
            "source_platform": self.platform_id,
            "source_tier": self.tier,
        }

    @abstractmethod
    async def fetch(self) -> list[dict]:
        """Fetch and return normalized event dicts for this platform."""
