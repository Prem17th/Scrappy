# Scrappy

CLI-first Python scraper, deduplicator, and magnitude-ranking tool for upcoming **in-person Bengaluru** events.

- **230 platforms** configured in `scrappy/config/platforms.yaml` (**215 enabled**, **15 disabled**, **208** across Tiers 1–3). In live testing, **~43** platforms actively returned events.
- Global filtering via `is_upcoming_event()` and `is_in_person_bengaluru()` removes past, cancelled/postponed, online/hybrid, and non-Bengaluru listings.
- Deduplicates cross-platform listings with RapidFuzz and scores events `0–100` (`[S]`–`[D]`).
- All default exports write to **`~/Downloads/events_export.csv`** (Excel-ready UTF-8-SIG).

## Install

```bash
pip install -e .
# or directly from GitHub:
pip install git+https://github.com/<user>/scrappy.git
```

For Tier 3 browser-rendered sites:

```bash
patchright install chromium
```

## Usage

Run `scrappy` with no arguments to open the interactive Rich CLI:

```text
Quick Commands: /run | /luma-search | /list --days 7 --sort date | /export csv | /stats
```

### Direct CLI Commands

```bash
# Interactive workstation
scrappy

# Fresh multi-platform sweep (Tiers 1, 2, 3)
scrappy run --tier 1,2,3

# Interruptible Luma keyword sweep (isolated Luma-only output + Downloads CSV)
scrappy luma-search
scrappy luma-search --deep --delay 0.4
scrappy luma-search --keywords "ai,startup,robotics" -o ./custom.csv

# Browse & filter saved events
scrappy list --days 7 --sort date --all
scrappy list --tier S,A --platform luma --search AI

# Summary counts & exports
scrappy stats
scrappy export                  # writes ~/Downloads/events_export.csv
scrappy export --format json    # writes ~/Downloads/events_export.json

# Capture login session for auth-gated Tier 4 platforms
scrappy auth linkedin_events
```

### Graceful `Ctrl+C`

Pressing `Ctrl+C` during `scrappy luma-search` preserves all events collected so far, cleans and geo-verifies them, saves the fresh Luma batch, prints the chronological table, and exports to `~/Downloads/events_export.csv`.

## Structure

```text
scrappy/
├── config/platforms.yaml
├── core/        # http_client, browser, extractor, dedup, ranker
├── adapters/    # base, tier1_api (+ Bevy/FOSS United/HasGeek/Luma sweep), tier2_html, tier3_browser
├── db/          # SQLite + SQLAlchemy schema & upsert
├── api/         # optional FastAPI endpoints (/events, /stats)
├── cli.py       # interactive Rich CLI & subcommands
└── luma_search_keywords_mega_list.txt
```

## Responsible Use

Please respect target platforms' rate limits, `robots.txt`, and terms of service. Use polite delays (default `--delay 0.4`) and avoid aggressive concurrent scraping.

## License

MIT
