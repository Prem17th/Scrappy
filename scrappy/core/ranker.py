from __future__ import annotations

HIGH_SIGNAL_KEYWORDS = (
    "summit", "festival", "conference", "hackathon", "world", "india",
    "ai", "llm", "expo", "marathon", "concert", "fest", "devfest", "bengaluru",
)


def score_event(event: dict) -> tuple[float, str]:
    """Compute a 0-100 magnitude score and S/A/B/C/D tier."""
    score = 15.0

    # Cross-platform presence is the strongest magnitude signal (capped when undated)
    cross = int(event.get("cross_platform_count", 1))
    buzz = min(35.0, (cross - 1) * 15.0)
    score += buzz if event.get("start_date") else min(5.0, buzz)

    # Tier bonus (API / major ticketing platforms)
    tier_bonus = {1: 15.0, 2: 10.0, 3: 18.0, 4: 12.0}
    score += tier_bonus.get(int(event.get("source_tier", 2)), 8.0)

    # Keyword signal
    haystack = f"{event.get('title', '')} {event.get('description', '')}".lower()
    hits = sum(1 for kw in HIGH_SIGNAL_KEYWORDS if kw in haystack)
    score += min(20.0, hits * 4.0)

    # Completeness bonus
    for field, pts in (("venue", 4.0), ("start_date", 4.0), ("image_url", 2.0), ("description", 2.0)):
        if event.get(field):
            score += pts

    score = round(max(0.0, min(100.0, score)), 1)
    if score >= 80:
        tier = "S"
    elif score >= 65:
        tier = "A"
    elif score >= 50:
        tier = "B"
    elif score >= 35:
        tier = "C"
    else:
        tier = "D"
    return score, tier


def rank_events(events: list[dict]) -> list[dict]:
    for ev in events:
        ev["magnitude_score"], ev["magnitude_tier"] = score_event(ev)
    return sorted(events, key=lambda x: x["magnitude_score"], reverse=True)
