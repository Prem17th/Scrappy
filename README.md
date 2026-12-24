<div align="center">

```text
███████╗ ██████╗██████╗  █████╗ ██████╗ ██████╗ ██╗   ██╗
██╔════╝██╔════╝██╔══██╗██╔══██╗██╔══██╗██╔══██╗╚██╗ ██╔╝
███████╗██║     ██████╔╝███████║██████╔╝██████╔╝ ╚████╔╝ 
╚════██║██║     ██╔══██╗██╔══██║██╔═══╝ ██╔═══╝   ╚██╔╝  
███████║╚██████╗██║  ██║██║  ██║██║     ██║        ██║   
╚══════╝ ╚═════╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝     ╚═╝        ╚═╝   
```

A CLI tool that discovers, cleans, and exports upcoming in-person Bengaluru events straight to your Downloads folder.

</div>

## How It Works

- Fetches upcoming events across configured Bengaluru event platforms (plus deep keyword sweeps on Luma).
- Filters out past, cancelled/postponed, online/hybrid, and non-Bengaluru listings.
- Deduplicates cross-platform entries with RapidFuzz and ranks them by magnitude (`S`–`D`).
- Exports clean, Excel-ready results to `~/Downloads/events_export.csv`.

## Installation

```bash
pip install git+https://github.com/Prem17th/Scrappy.git
```

## Commands

| Command | Description |
| --- | --- |
| `scrappy` | Opens the interactive CLI. |
| `scrappy run` / `/run` | Fresh multi-platform sweep across Tiers 1–3, saves to DB, and exports CSV to Downloads. |
| `scrappy luma-search` / `/luma-search` | Interruptible Luma-only keyword sweep (press `Ctrl+C` anytime to stop and save fresh results to Downloads). Supports `--deep`, `--keywords`, `--delay`, and `-o`. |
| `scrappy list` / `/list` | Browse and filter saved events (`--days`, `--sort`, `--tier`, `--platform`, `--search`, `--all`). |
| `scrappy export` / `/export` | Export events as CSV or JSON (`--format json`) to `~/Downloads/`. |
| `scrappy stats` / `/stats` | Show summary counts of saved events. |
| `scrappy auth` | Capture a login session for auth-gated platforms. |
