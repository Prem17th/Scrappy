from __future__ import annotations

import argparse
import asyncio
import csv
import json
import shlex
import sys
from datetime import datetime, timedelta
from pathlib import Path

_PKG_DIR = str(Path(__file__).resolve().parent)
if _PKG_DIR not in sys.path:
    sys.path.insert(0, _PKG_DIR)

import yaml
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from sqlalchemy import delete, func, or_, select

from adapters.tier1_api import Tier1ApiAdapter, sweep_luma_keywords
from adapters.tier2_html import Tier2HtmlAdapter
from adapters.tier3_browser import Tier3BrowserAdapter, fetch_tier3_batch
from core.browser import capture_auth_session
from core.dedup import deduplicate_events
from core.extractor import clean_title, is_bengaluru_relevant, is_junk_title, is_upcoming_event
from core.ranker import rank_events
from db.models import Event, init_db, upsert_events

CONFIG_PATH = Path(__file__).resolve().parent / "config" / "platforms.yaml"
LUMA_KEYWORDS_PATH = Path(__file__).resolve().parent / "luma_search_keywords_mega_list.txt"
console = Console()


def _default_export_path(filename: str) -> Path:
    downloads_dir = Path.home() / "Downloads"
    downloads_dir.mkdir(parents=True, exist_ok=True)
    return downloads_dir / filename


def load_luma_keywords(raw_override: str | None = None) -> list[str]:
    if raw_override:
        items = [x.strip() for x in raw_override.split(",")]
    elif LUMA_KEYWORDS_PATH.exists():
        items = [
            line.strip()
            for line in LUMA_KEYWORDS_PATH.read_text(encoding="utf-8").splitlines()
        ]
    else:
        raise SystemExit(f"Missing keyword file: {LUMA_KEYWORDS_PATH}")
    seen: set[str] = set()
    out: list[str] = []
    for k in items:
        if len(k) < 2 or k.startswith("#"):
            continue
        kl = k.lower()
        if kl not in seen:
            seen.add(kl)
            out.append(k)
    return out


async def run_luma_search(
    keywords_override: str | None = None,
    delay: float = 0.4,
    deep: bool = False,
    output: str | None = None,
) -> None:
    keywords = load_luma_keywords(keywords_override)
    console.print(f"[dim]Loaded {len(keywords)} unique keywords for Luma Bengaluru sweep (deep={deep}, delay={delay}s)...[/dim]")
    try:
        raw_events = await sweep_luma_keywords(keywords, delay=delay, deep=deep)
    except KeyboardInterrupt:
        raw_events = []
    filtered = []
    for e in raw_events:
        title = clean_title(e.get("title", ""))
        if not title or is_junk_title(title):
            continue
        e["title"] = title
        if is_upcoming_event(e) and is_bengaluru_relevant(e):
            filtered.append(e)
    deduped = deduplicate_events(filtered)
    ranked = sorted(rank_events(deduped), key=lambda e: (e.get("start_date") or "9999", -e.get("magnitude_score", 0)))
    console.print(f"[green]Luma sweep saved:[/green] {len(raw_events)} raw → {len(filtered)} clean → {len(ranked)} unique Luma events.")

    if not ranked:
        console.print("[yellow]No verified upcoming in-person Bengaluru Luma events found.[/yellow]")
        return

    # Clear previous rows only after we have a non-empty fresh batch
    SessionLocal = init_db()
    with SessionLocal() as session:
        session.execute(delete(Event))
        session.commit()
        upsert_events(session, ranked)

    render_status_bar(synced_now=True)

    # Render table from fresh Luma sweep ONLY (do not mix scrappy.db rows)
    table = Table(box=box.ROUNDED, border_style="grey42", header_style="bold grey82", expand=True)
    table.add_column("Tier", width=5, justify="center", no_wrap=True)
    table.add_column("Event Title", min_width=32, max_width=44, no_wrap=True, overflow="ellipsis")
    table.add_column("Date", width=13, no_wrap=True)
    table.add_column("Venue", max_width=24, no_wrap=True, overflow="ellipsis", style="cyan")
    table.add_column("Platform", width=12, no_wrap=True, style="grey70")
    for e in ranked:
        t = (e.get("magnitude_tier") or "D").upper()
        table.add_row(
            Text(f"[{t}]", style=TIER_COLORS.get(t, "white")),
            e.get("title", ""),
            _format_date(e.get("start_date", "")),
            e.get("venue") or "—",
            "luma",
        )
    console.print(table)

    # Export CSV from fresh Luma sweep ONLY
    target = Path(output) if output else _default_export_path("events_export.csv")
    headers = ["Tier", "Score", "Title", "Date", "End Date", "Venue", "Category", "Price", "Platform", "URL"]
    with target.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for e in ranked:
            writer.writerow([
                e.get("magnitude_tier", "D"),
                e.get("magnitude_score", 0),
                e.get("title", ""),
                e.get("start_date", ""),
                e.get("end_date", ""),
                e.get("venue", ""),
                e.get("category", "tech"),
                e.get("price", ""),
                "luma",
                e.get("canonical_url", ""),
            ])
    console.print(f"[green]Exported[/green] {len(ranked)} Luma events to {target}")

BANNER_LINES = [
    "███████╗ ██████╗██████╗  █████╗ ██████╗ ██████╗ ██╗   ██╗",
    "██╔════╝██╔════╝██╔══██╗██╔══██╗██╔══██╗██╔══██╗╚██╗ ██╔╝",
    "███████╗██║     ██████╔╝███████║██████╔╝██████╔╝ ╚████╔╝ ",
    "╚════██║██║     ██╔══██╗██╔══██║██╔═══╝ ██╔═══╝   ╚██╔╝  ",
    "███████║╚██████╗██║  ██║██║  ██║██║     ██║        ██║   ",
    "╚══════╝ ╚═════╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝     ╚═╝        ╚═╝   ",
]
GRADIENT_STOPS = (
    (224, 122, 95),   # #E07A5F terracotta
    (242, 204, 143),  # #F2CC8F amber
    (248, 245, 238),  # #F8F5EE warm cream
)
TIER_COLORS = {
    "S": "bold bright_cyan",
    "A": "bold green",
    "B": "bold yellow",
    "C": "bold dark_orange",
    "D": "bold medium_purple",
}


def _lerp_hex(t: float) -> str:
    if t <= 0.5:
        u = t * 2
        a, b = GRADIENT_STOPS[0], GRADIENT_STOPS[1]
    else:
        u = (t - 0.5) * 2
        a, b = GRADIENT_STOPS[1], GRADIENT_STOPS[2]
    r = int(a[0] + (b[0] - a[0]) * u)
    g = int(a[1] + (b[1] - a[1]) * u)
    bl = int(a[2] + (b[2] - a[2]) * u)
    return f"#{r:02x}{g:02x}{bl:02x}"


def _format_date(raw: str) -> str:
    if not raw:
        return "TBD"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.strftime("%b %d, %Y")
    except ValueError:
        return raw[:10]


def render_banner() -> None:
    console.print()
    for line in BANNER_LINES:
        txt = Text()
        width = max(1, len(line) - 1)
        for i, ch in enumerate(line):
            txt.append(ch, style=_lerp_hex(i / width) if ch != " " else "")
        console.print(txt)
    console.print()


def load_platforms() -> list[dict]:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f).get("platforms", [])


def build_adapter(platform: dict):
    tier = int(platform.get("tier", 2))
    if tier == 1:
        return Tier1ApiAdapter(platform)
    if tier == 2:
        return Tier2HtmlAdapter(platform)
    return Tier3BrowserAdapter(platform)


async def run_scrape(tiers: set[int]) -> None:
    platforms = [
        p for p in load_platforms()
        if p.get("enabled", True) and int(p.get("tier", 0)) in tiers
    ]
    console.print(f"[dim]Running Scrappy for {len(platforms)} platforms (tiers: {sorted(tiers)})...[/dim]")

    raw_events: list[dict] = []
    tier3_plats = [p for p in platforms if int(p.get("tier", 0)) >= 3]
    for p in platforms:
        if int(p.get("tier", 0)) >= 3:
            continue
        adapter = build_adapter(p)
        try:
            items = await adapter.fetch()
            console.print(f"  [{p['tier']}] {p['id']}: {len(items)} events")
            raw_events.extend(items)
        except Exception as exc:
            console.print(f"  [{p['tier']}] {p['id']}: [red]failed[/red] ({exc})")

    if tier3_plats:
        batch = await fetch_tier3_batch(tier3_plats, concurrency=3, per_site_timeout=90)
        for p in tier3_plats:
            items = batch.get(p["id"], [])
            console.print(f"  [{p['tier']}] {p['id']}: {len(items)} events")
            raw_events.extend(items)

    filtered = []
    for e in raw_events:
        title = clean_title(e.get("title", ""))
        if not title or is_junk_title(title):
            continue
        e["title"] = title
        if is_upcoming_event(e) and is_bengaluru_relevant(e):
            filtered.append(e)
    deduped = deduplicate_events(filtered)
    ranked = rank_events(deduped)

    SessionLocal = init_db()
    with SessionLocal() as session:
        session.execute(delete(Event))
        session.commit()
        upserted = upsert_events(session, ranked)
    console.print(f"[green]Done:[/green] {len(raw_events)} raw → {len(filtered)} clean → {len(deduped)} unique → {upserted} upserted.")


def export_events(fmt: str = "csv", output: str | None = None) -> None:
    SessionLocal = init_db()
    with SessionLocal() as session:
        rows = session.scalars(select(Event).order_by(Event.start_date.asc(), Event.magnitude_score.desc())).all()
    target = Path(output) if output else _default_export_path(f"events_export.{fmt}")
    if fmt == "json":
        target.write_text(json.dumps([e.to_dict() for e in rows], indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        headers = ["Tier", "Score", "Title", "Date", "End Date", "Venue", "Category", "Price", "Platform", "URL"]
        with target.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for e in rows:
                writer.writerow([
                    e.magnitude_tier,
                    e.magnitude_score,
                    e.title,
                    e.start_date,
                    e.end_date,
                    e.venue,
                    e.category,
                    e.price,
                    e.source_platforms or e.source_platform,
                    e.canonical_url,
                ])
    console.print(f"[green]Exported[/green] {len(rows)} events to {target}")


def render_status_bar(synced_now: bool = False) -> None:
    SessionLocal = init_db()
    with SessionLocal() as session:
        total = session.scalar(select(func.count(Event.id))) or 0
        last_dt = session.scalar(select(func.max(Event.updated_at)))
    if synced_now or last_dt is None:
        last_sync = datetime.now().strftime("%b %d %I:%M %p")
    else:
        last_sync = (last_dt.astimezone() if last_dt.tzinfo else last_dt).strftime("%b %d %I:%M %p")
    status = Text(no_wrap=True)
    status.append("● ", style="#E07A5F")
    status.append(
        f"{total} event platforms  •  Bengaluru, IN  •  DB: scrappy.db  •  Sync: {last_sync}",
        style="grey82",
    )
    console.print(Panel(status, box=box.ROUNDED, border_style="grey42", padding=(0, 1), expand=False))


def list_events(
    tiers: set[str] | None = None,
    platform: str | None = None,
    search: str | None = None,
    limit: int = 12,
    sort: str = "score",
    days: int | None = None,
    show_all: bool = False,
) -> None:
    SessionLocal = init_db()
    with SessionLocal() as session:
        stmt = select(Event)
        if tiers:
            stmt = stmt.where(Event.magnitude_tier.in_(sorted(tiers)))
        if platform:
            stmt = stmt.where(Event.source_platform == platform.lower())
        if search:
            like = f"%{search}%"
            stmt = stmt.where(or_(Event.title.ilike(like), Event.venue.ilike(like), Event.description.ilike(like)))
        if days is not None:
            today_str = datetime.now().strftime("%Y-%m-%d")
            end_str = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")
            stmt = stmt.where(Event.start_date >= today_str, Event.start_date <= f"{end_str}T23:59:59")
        order_col = Event.start_date.asc() if sort == "date" else Event.magnitude_score.desc()
        stmt = stmt.order_by(order_col)
        if not show_all:
            stmt = stmt.limit(limit)
        rows = session.scalars(stmt).all()

    if not rows:
        console.print("[yellow]No events match the current filters.[/yellow]")
        return

    table = Table(box=box.ROUNDED, border_style="grey42", header_style="bold grey82", expand=True)
    table.add_column("Tier", width=5, justify="center", no_wrap=True)
    table.add_column("Event Title", min_width=32, max_width=44, no_wrap=True, overflow="ellipsis")
    table.add_column("Date", width=13, no_wrap=True)
    table.add_column("Venue", max_width=24, no_wrap=True, overflow="ellipsis", style="cyan")
    table.add_column("Platform", width=18, no_wrap=True, overflow="ellipsis", style="grey70")

    for e in rows:
        t = (e.magnitude_tier or "D").upper()
        badge = Text(f"[{t}]", style=TIER_COLORS.get(t, "white"))
        table.add_row(
            badge,
            e.title,
            _format_date(e.start_date),
            e.venue or "Bengaluru",
            e.source_platform,
        )
    console.print(table)


def show_stats() -> None:
    SessionLocal = init_db()
    with SessionLocal() as session:
        total = session.scalar(select(func.count(Event.id))) or 0
        merged = session.scalar(select(func.count(Event.id)).where(Event.cross_platform_count > 1)) or 0
        by_tier = dict(
            session.execute(
                select(Event.magnitude_tier, func.count(Event.id)).group_by(Event.magnitude_tier)
            ).all()
        )
        by_platform = sorted(
            session.execute(
                select(Event.source_platform, func.count(Event.id)).group_by(Event.source_platform)
            ).all(),
            key=lambda x: x[1],
            reverse=True,
        )

    console.print(f"[bold]Total unique events:[/bold] {total}")
    console.print(f"[bold]Cross-platform merges:[/bold] {merged}")
    console.print("\n[bold]By Tier:[/bold]")
    for t in ("S", "A", "B", "C", "D"):
        console.print(f"  [{TIER_COLORS[t]}][{t}][/{TIER_COLORS[t]}] {by_tier.get(t, 0)}")
    console.print("\n[bold]By Platform:[/bold]")
    for plat, count in by_platform:
        console.print(f"  {plat:<30} {count}")


def _parse_list_flags(tokens: list[str]) -> tuple[set[str] | None, str | None, str | None, int, str, int | None, bool]:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--tier", default=None)
    p.add_argument("--platform", default=None)
    p.add_argument("--search", default=None)
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--sort", choices=("score", "date"), default="score")
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--all", action="store_true")
    ns, _ = p.parse_known_args(tokens)
    tiers = {x.strip().upper() for x in ns.tier.split(",") if x.strip()} if ns.tier else None
    return tiers, ns.platform, ns.search, ns.limit, ns.sort, ns.days, ns.all


def interactive_shell() -> None:
    render_banner()
    render_status_bar()
    while True:
        console.print("[dim]Quick Commands: /run | /luma-search | /list --days 7 --sort date | /export csv | /stats[/dim]")
        try:
            raw = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print()
            break
        if not raw:
            continue
        parts = shlex.split(raw)
        cmd = parts[0].lower()
        args = parts[1:]
        if cmd in ("/quit", "/exit", "quit", "exit"):
            break
        elif cmd == "/run":
            asyncio.run(run_scrape({1, 2, 3}))
            render_status_bar(synced_now=True)
            list_events(sort="date", show_all=True)
        elif cmd == "/luma-search":
            lp = argparse.ArgumentParser(add_help=False)
            lp.add_argument("--deep", action="store_true")
            lp.add_argument("--keywords", default=None)
            lp.add_argument("--delay", type=float, default=0.4)
            lns, _ = lp.parse_known_args(args)
            asyncio.run(run_luma_search(lns.keywords, lns.delay, lns.deep))
        elif cmd == "/list":
            tiers, plat, search, limit, sort, days, show_all = _parse_list_flags(args)
            list_events(tiers, plat, search, limit, sort, days, show_all)
        elif cmd == "/stats":
            show_stats()
        elif cmd == "/export":
            fmt = args[0].lower() if args and args[0].lower() in ("json", "csv") else "csv"
            export_events(fmt, None)
        elif cmd == "/help":
            console.print("Commands: /run, /list [--tier S,A] [--platform luma] [--search AI], /stats, /export json|csv, /quit")
        else:
            console.print(f"[yellow]Unknown command:[/yellow] {cmd} (try /help)")


def main() -> None:
    if len(sys.argv) == 1:
        interactive_shell()
        return

    parser = argparse.ArgumentParser(prog="scrappy", description="Bengaluru Event Scraper & Ranking Engine")
    sub = parser.add_subparsers(dest="command", required=True)

    auth_p = sub.add_parser("auth", help="Open stealth browser to capture login session")
    auth_p.add_argument("platform_id")

    run_p = sub.add_parser("run", help="Run scrapers by tier")
    run_group = run_p.add_mutually_exclusive_group(required=True)
    run_group.add_argument("--tier", help="Comma-separated tiers, e.g. 1,2")
    run_group.add_argument("--all", action="store_true", help="Run tiers 1, 2, 3, and 4")

    exp_p = sub.add_parser("export", help="Export events from SQLite")
    exp_p.add_argument("--format", choices=("json", "csv"), default="csv")
    exp_p.add_argument("-o", "--output", default=None)

    list_p = sub.add_parser("list", help="Browse events in the terminal")
    list_p.add_argument("--tier", default=None, help="Comma-separated tiers, e.g. S,A")
    list_p.add_argument("--platform", default=None)
    list_p.add_argument("--search", default=None)
    list_p.add_argument("--limit", type=int, default=30)
    list_p.add_argument("--sort", choices=("score", "date"), default="score")
    list_p.add_argument("--days", type=int, default=None)
    list_p.add_argument("--all", action="store_true")

    sub.add_parser("stats", help="Show summary counts from SQLite")

    ls_p = sub.add_parser("luma-search", help="Run interruptible Luma keyword sweep")
    ls_p.add_argument("--deep", action="store_true", help="Enable snowball keyword expansion")
    ls_p.add_argument("--keywords", default=None, help="Comma-separated custom keywords")
    ls_p.add_argument("--delay", type=float, default=0.4, help="Polite delay between requests (seconds)")
    ls_p.add_argument("-o", "--output", default=None)

    args = parser.parse_args()
    if args.command == "auth":
        platforms = {p["id"]: p for p in load_platforms()}
        if args.platform_id not in platforms:
            raise SystemExit(f"Unknown platform_id: {args.platform_id}")
        saved = asyncio.run(capture_auth_session(args.platform_id, platforms[args.platform_id]["url"]))
        console.print(f"[green]Saved session to[/green] {saved}")
    elif args.command == "run":
        tiers = {1, 2, 3, 4} if args.all else {int(x.strip()) for x in args.tier.split(",") if x.strip()}
        asyncio.run(run_scrape(tiers))
    elif args.command == "export":
        export_events(args.format, args.output)
    elif args.command == "list":
        tier_set = {x.strip().upper() for x in args.tier.split(",") if x.strip()} if args.tier else None
        list_events(tier_set, args.platform, args.search, args.limit, args.sort, args.days, args.all)
    elif args.command == "stats":
        show_stats()
    elif args.command == "luma-search":
        asyncio.run(run_luma_search(args.keywords, args.delay, args.deep, args.output))


if __name__ == "__main__":
    main()
