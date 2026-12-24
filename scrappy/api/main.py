from __future__ import annotations

from fastapi import FastAPI, Query
from sqlalchemy import func, or_, select

from db.models import Event, init_db

app = FastAPI(title="Scrappy — Bengaluru Events API", version="1.0.0")
SessionLocal = init_db()


@app.get("/")
def root():
    return {"status": "ok", "endpoints": ["/events", "/stats", "/docs"]}


@app.get("/events")
def list_events(
    tier: str | None = Query(default=None, description="Magnitude tier: S, A, B, C, or D"),
    category: str | None = Query(default=None),
    date: str | None = Query(default=None, description="ISO date prefix, e.g. 2026-12-25"),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    with SessionLocal() as session:
        stmt = select(Event)
        if tier:
            stmt = stmt.where(Event.magnitude_tier == tier.upper())
        if category:
            stmt = stmt.where(Event.category == category.lower())
        if date:
            stmt = stmt.where(Event.start_date.startswith(date))
        if search:
            like = f"%{search}%"
            stmt = stmt.where(or_(Event.title.ilike(like), Event.description.ilike(like), Event.venue.ilike(like)))
        stmt = stmt.order_by(Event.magnitude_score.desc()).offset(offset).limit(limit)
        rows = session.scalars(stmt).all()
        return {"count": len(rows), "events": [r.to_dict() for r in rows]}


@app.get("/stats")
def get_stats():
    with SessionLocal() as session:
        total = session.scalar(select(func.count(Event.id))) or 0
        by_tier = dict(
            session.execute(
                select(Event.magnitude_tier, func.count(Event.id)).group_by(Event.magnitude_tier)
            ).all()
        )
        by_category = dict(
            session.execute(
                select(Event.category, func.count(Event.id)).group_by(Event.category)
            ).all()
        )
        by_platform = dict(
            session.execute(
                select(Event.source_platform, func.count(Event.id)).group_by(Event.source_platform)
            ).all()
        )
        merged_events = (
            session.scalar(select(func.count(Event.id)).where(Event.cross_platform_count > 1)) or 0
        )
        last_updated_dt = session.scalar(select(func.max(Event.updated_at)))
        return {
            "total_events": total,
            "merged_events": merged_events,
            "last_updated": last_updated_dt.isoformat() if last_updated_dt else "",
            "by_tier": by_tier,
            "by_category": by_category,
            "by_platform": by_platform,
        }
