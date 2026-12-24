from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from sqlalchemy import DateTime, Float, Integer, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

DB_PATH = Path(__file__).resolve().parent.parent / "scrappy.db"


class Base(DeclarativeBase):
    pass


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedup_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    canonical_url: Mapped[str] = mapped_column(String(1024), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(512), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    start_date: Mapped[str] = mapped_column(String(64), index=True, default="")
    end_date: Mapped[str] = mapped_column(String(64), default="")
    venue: Mapped[str] = mapped_column(String(256), default="")
    city: Mapped[str] = mapped_column(String(64), default="Bengaluru")
    category: Mapped[str] = mapped_column(String(64), index=True, default="general")
    price: Mapped[str] = mapped_column(String(64), default="")
    source_platform: Mapped[str] = mapped_column(String(64), index=True)
    source_platforms: Mapped[str] = mapped_column(Text, default="")
    source_tier: Mapped[int] = mapped_column(Integer, index=True, default=1)
    cross_platform_count: Mapped[int] = mapped_column(Integer, default=1)
    magnitude_score: Mapped[float] = mapped_column(Float, index=True, default=0.0)
    magnitude_tier: Mapped[str] = mapped_column(String(2), index=True, default="D")
    image_url: Mapped[str] = mapped_column(String(1024), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "dedup_hash": self.dedup_hash,
            "canonical_url": self.canonical_url,
            "title": self.title,
            "description": self.description,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "venue": self.venue,
            "city": self.city,
            "category": self.category,
            "price": self.price,
            "source_platform": self.source_platform,
            "source_platforms": self.source_platforms,
            "source_tier": self.source_tier,
            "cross_platform_count": self.cross_platform_count,
            "magnitude_score": self.magnitude_score,
            "magnitude_tier": self.magnitude_tier,
            "image_url": self.image_url,
            "updated_at": self.updated_at.isoformat() if self.updated_at else "",
        }


def get_engine(db_url: str | None = None):
    url = db_url or f"sqlite:///{DB_PATH}"
    return create_engine(url, connect_args={"check_same_thread": False})


def init_db(db_url: str | None = None) -> sessionmaker[Session]:
    engine = get_engine(db_url)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def upsert_events(session: Session, records: Iterable[dict]) -> int:
    count = 0
    for rec in records:
        dedup_hash = rec["dedup_hash"]
        canonical_url = rec["canonical_url"]
        existing = session.scalar(
            select(Event).where(
                (Event.dedup_hash == dedup_hash) | (Event.canonical_url == canonical_url)
            )
        )
        if existing:
            for key, value in rec.items():
                if key == "id":
                    continue
                if value not in (None, ""):
                    setattr(existing, key, value)
        else:
            session.add(Event(**rec))
        count += 1
    session.commit()
    return count
