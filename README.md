# Hackathon Scout

A tiny agent that watches the web for **healthcare / bioinformatics / biotech / pharma / medtech hackathons**, publishes them as a filterable website, and pings you the moment something new appears. Chat messages carry name + link only; all metadata lands in the website, a Notion table and calendar/RSS feeds.

**Website:** https://pollysoma.github.io/hackathon-scout/ (search, topic / country / format / month filters, shareable filtered links, "Add to Google Calendar", plus `events.ics`, `feed.xml` and `events.json` feeds).

## How it works

```
Devpost API ──────────┐   dedupe → drop listicles → keyword filter
MLH calendars ────────┤   → open each event page, read schema.org     ┌─ Telegram (all runs)
grand-challenge API ──┤     Event data (dates, city, online/onsite)   ├─ Discord (daily 12:00
Kaggle API (opt.) ────┼→  → parse dates/deadline/country → topics ──►┤   Munich digest only)
Listing pages ────────┤   → Claude relevance screen → catalog         ├─ Notion database
Web search sweeps ────┘     (Brave API, or DuckDuckGo fallback)       └─ docs/ website + feeds
                        seen.json (notified) · events.json (full catalog, powers /all + site)
```

## Project structure

```
agent.py                        the scanner: sources → filter → enrich → notify
parser.py                       date-range / deadline / country extraction (EN+DE)
event_page.py                   reads schema.org Event JSON-LD from event pages
build_site.py                   builds the website + ICS/RSS/JSON feeds into docs/
notion_sync.py                  upserts the catalog into a Notion database
poller.py                       Telegram command handler (/search, /all)
config.yaml                     keywords, sources, sweep queries — edit freely, no code
requirements.txt                requests, beautifulsoup4, pyyaml, anthropic
seen.json                       ids already announced (reset to re-announce)
events.json                     full event catalog, committed by the scan run
latest_digest.md                snapshot of the most recent digest
docs/                           the generated website (GitHub Pages)
.env.example                    template for local runs (secrets live in Actions)
.github/workflows/
  scan.yml                      daily scan at 12:00 GMT+2 (DST-proof dual cron)
  command-poller.yml            polls Telegram every 5 min for commands
```

## Commands & channels

Telegram: `/search` runs a scan whose new finds go to Telegram only; `/all` lists every known upcoming event. Discord has no commands — it just receives the daily digest.

## Setup

**Website:** Settings → Pages → *Deploy from a branch* → `main`, folder `/docs`. The scan rebuilds it daily; `python build_site.py` rebuilds it locally.

**Secrets:** add repository secrets: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID`, `NOTION_TOKEN`, `NOTION_DATABASE_ID`, `ANTHROPIC_API_KEY` (relevance filter: also hides off-topic events from the site), optionally `KAGGLE_USERNAME` + `KAGGLE_KEY`, and `BRAVE_SEARCH_API_KEY` (recommended: DuckDuckGo usually blocks GitHub's runners, so without it the web sweeps find little; Brave's monthly free credit covers most of a daily scan). Then trigger *Hackathon scan* manually once to seed `events.json`. The workflow's **reset_seen** input forgets announced events so everything is re-sent on that run. Local test: `SCOUT_DRY=1 python agent.py`.

## Tuning (config.yaml)

- `topics` — the topic tags used for the website filters and the Notion *Topics* column (regexes). Events with no health/bio topic at all are left off the website.
- `listing_title_patterns` / `listing_url_patterns` — what counts as a listicle or aggregator page ("Top 10 health hackathons 2026") rather than an event.
- `page_enrich*` — how many event pages are opened per run and how often they're re-checked.
- `site` — website title, tagline, public URL, and how long undated events stay listed without being re-found.
