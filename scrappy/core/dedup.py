from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit, urlunsplit

from rapidfuzz import fuzz


def normalize_url(url: str) -> str:
    if not url:
        return ""
    parts = urlsplit(url.strip())
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def make_dedup_hash(title: str, start_date: str) -> str:
    date_part = (start_date or "")[:10]
    key = f"{normalize_title(title)}|{date_part}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def deduplicate_events(events: list[dict], threshold: int = 86) -> list[dict]:
    """Deduplicate events across platforms using RapidFuzz title similarity + date prefix."""
    # ponytail: O(n^2) scan; fine for <10k events, bucket by start_date if larger
    merged: list[dict] = []
    for ev in events:
        title = ev.get("title", "").strip()
        if not title:
            continue
        norm_title = normalize_title(title)
        date_prefix = (ev.get("start_date") or "")[:10]
        canonical_url = normalize_url(ev.get("canonical_url", ""))
        platform = ev.get("source_platform", "unknown")

        match = None
        for existing in merged:
            same_date = (existing.get("start_date") or "")[:10] == date_prefix
            same_url = canonical_url and canonical_url == existing.get("canonical_url")
            if same_url or (same_date and fuzz.token_set_ratio(norm_title, existing["_norm_title"]) >= threshold):
                match = existing
                break

        if match is None:
            item = dict(ev)
            item["canonical_url"] = canonical_url or ev.get("canonical_url", "")
            item["dedup_hash"] = make_dedup_hash(title, ev.get("start_date", ""))
            item["_norm_title"] = norm_title
            item["_platforms"] = {platform}
            item["source_platforms"] = platform
            item["cross_platform_count"] = 1
            merged.append(item)
        else:
            match["_platforms"].add(platform)
            match["source_platforms"] = ",".join(sorted(match["_platforms"]))
            match["cross_platform_count"] = len(match["_platforms"])
            for field in ("description", "venue", "price", "image_url", "end_date"):
                if not match.get(field) and ev.get(field):
                    match[field] = ev[field]

    for item in merged:
        item.pop("_norm_title", None)
        item.pop("_platforms", None)
    return merged
