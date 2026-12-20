# Hackathon Scout

A tiny agent that watches the web for **healthcare / bioinformatics / biotech / pharma / medtech hackathons**, and publishes them as a filterable website with calendar/RSS feeds (plus an optional Notion table).

**Website:** https://pollysoma.github.io/hackathon-scout/ (search, topic / country / format / month filters, shareable filtered links, "Add to Google Calendar", plus `events.ics`, `feed.xml` and `events.json` feeds).

## How it works

```
Devpost API ──────────┐   dedupe → drop listicles → keyword filter
MLH calendars ────────┤   → open each event page, read schema.org
grand-challenge API ──┤     Event data (dates, city, online/onsite)   ┌─ docs/ website + feeds
Kaggle API (opt.) ────┼→  → parse dates/deadline/country → topics ──►┼─ Notion database (opt.)
Listing pages ────────┤   → Claude relevance screen → catalog         └─ latest_digest.md
Web search sweeps ────┘     (Brave API, or DuckDuckGo fallback)
                        seen.json (already in a digest) · events.json (full catalog, powers the site)
```

## Project structure

```
agent.py                        the scanner: sources → filter → enrich → catalog
parser.py                       date-range / deadline / country extraction (EN+DE)
event_page.py                   reads schema.org Event JSON-LD from event pages
build_site.py                   builds the website + ICS/RSS/JSON feeds into docs/
notion_sync.py                  upserts the catalog into a Notion database
config.yaml                     keywords, sources, sweep queries — edit freely, no code
requirements.txt                requests, beautifulsoup4, pyyaml, anthropic
seen.json                       ids already reported in a digest
events.json                     full event catalog, committed by the scan run
latest_digest.md                new finds of the most recent scan
docs/                           the generated website (GitHub Pages)
.env.example                    template for local runs (secrets live in Actions)
.github/workflows/
  scan.yml                      daily scan at 12:00 Munich time (DST-proof dual cron)
```

## Setup

**Website:** Settings → Pages → *Deploy from a branch* → `main`, folder `/docs`. The scan rebuilds it daily; `python build_site.py` rebuilds it locally.

**Secrets:** all optional. `BRAVE_SEARCH_API_KEY` (recommended, see below), `ANTHROPIC_API_KEY` (relevance filter: also hides off-topic events from the site), `NOTION_TOKEN` + `NOTION_DATABASE_ID` (Notion table), `KAGGLE_USERNAME` + `KAGGLE_KEY` (Kaggle source). About `BRAVE_SEARCH_API_KEY`: DuckDuckGo usually blocks GitHub's runners, so without it the web sweeps find little; Brave's monthly free credit covers most of a daily scan. Then trigger *Hackathon scan* manually once to seed `events.json`. The workflow's **reset_seen** input forgets which events were already reported, so that run's digest lists everything again. Local test: `SCOUT_DRY=1 python agent.py`.

## Tuning (config.yaml)

- `topics` — the topic tags used for the website filters and the Notion *Topics* column (regexes). Events with no health/bio topic at all are left off the website.
- `listing_title_patterns` / `listing_url_patterns` — what counts as a listicle or aggregator page ("Top 10 health hackathons 2026") rather than an event.
- `page_enrich*` — how many event pages are opened per run and how often they're re-checked.
- `site` — website title, tagline, public URL, and how long undated events stay listed without being re-found.
