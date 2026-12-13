#!/usr/bin/env python3
"""Build the public website from events.json -> docs/

Outputs (all static, served by GitHub Pages from the docs/ folder):
  docs/index.html   browsable, filterable list (search, topic, country,
                    format, month) — data is embedded, no backend needed
  docs/events.json  the public event list (for other tools / scripts)
  docs/events.ics   calendar feed: subscribe in Google/Apple/Outlook calendar
  docs/feed.xml     RSS feed of newly found events

Only current events are published. Left out: past events, undated ones no
source has reported for `site.undated_stale_days`, those the relevance filter
marked off-topic, and those with no health/bio topic at all. Run locally: `python build_site.py`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
from email.utils import format_datetime
from pathlib import Path

import yaml

from parser import event_status

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs"
CONFIG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
SITE = CONFIG.get("site") or {}
TITLE = SITE.get("title", "Health & Bio Hackathons")
TAGLINE = SITE.get("tagline", "")
BASE_URL = (SITE.get("base_url") or "").rstrip("/") + "/"

PUBLIC_FIELDS = ("id", "title", "url", "start", "end", "reg_deadline", "location",
                 "country", "format", "topics", "organizer", "description",
                 "dates", "source", "first_seen")


def public_events(today: dt.date) -> list[dict]:
    raw = json.loads((ROOT / "events.json").read_text(encoding="utf-8")).get("events", {})
    stale_before = (today - dt.timedelta(days=int(SITE.get("undated_stale_days", 30)))).isoformat()
    out = []
    for r in raw.values():
        if r.get("hidden") or not r.get("topics"):
            continue  # off-topic per Claude, or no health/bio signal at all
        status = event_status(r, today)
        if status == "Past":
            continue
        if not r.get("start") and (r.get("last_seen") or "") < stale_before:
            continue  # undated and not found by any source for a while: likely over
        years = [int(y) for y in re.findall(r"\b(20\d\d)\b", r.get("title", ""))]
        if not r.get("start") and years and max(years) < today.year:
            continue  # undated, but the title names a past edition ("... 2025")
        ev = {k: r[k] for k in PUBLIC_FIELDS if r.get(k)}
        ev["status"] = status
        if ev.get("source", "").startswith("Web sweep"):
            ev["source"] = "Web search"
        out.append(ev)
    out.sort(key=lambda e: (e.get("start") is None, e.get("start") or "",
                            e.get("title", "").lower()))
    return out


# --------------------------------------------------------------------------- #
#  Calendar (ICS) + RSS
# --------------------------------------------------------------------------- #

def _ics_escape(s: str) -> str:
    return (s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r", "").replace("\n", "\\n"))


def _fold(line: str) -> str:
    """RFC 5545: lines longer than 75 octets are folded."""
    b = line.encode("utf-8")
    if len(b) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        enc = ch.encode("utf-8")
        if len(cur) + len(enc) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += enc
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def build_ics(events: list[dict], now: dt.datetime) -> str:
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//hackathon-scout//EN",
             "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_ics_escape(TITLE)}",
             "X-PUBLISHED-TTL:PT12H"]
    for e in events:
        if not e.get("start"):
            continue  # a calendar entry needs a date
        start = dt.date.fromisoformat(e["start"])
        end = dt.date.fromisoformat(e.get("end") or e["start"]) + dt.timedelta(days=1)
        desc = "\n".join(v for v in (
            e.get("description", ""),
            "Topics: " + ", ".join(e.get("topics", [])) if e.get("topics") else "",
            f"Apply by {e['reg_deadline']}" if e.get("reg_deadline") else "",
            e["url"]) if v)
        lines += ["BEGIN:VEVENT", f"UID:{e['id']}@hackathon-scout", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}",
                  f"SUMMARY:{_ics_escape(e['title'])}", f"URL:{e['url']}",
                  f"DESCRIPTION:{_ics_escape(desc)}"]
        if e.get("location"):
            lines.append(f"LOCATION:{_ics_escape(e['location'])}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


def build_rss(events: list[dict], now: dt.datetime) -> str:
    newest = sorted(events, key=lambda e: e.get("first_seen", ""), reverse=True)[:50]
    items = []
    for e in newest:
        when = " · ".join(v for v in (
            f"{e['start']}" + (f" to {e['end']}" if e.get("end") and e["end"] != e["start"] else "")
            if e.get("start") else "", e.get("location", "")) if v)
        body = " — ".join(v for v in (when, e.get("description", "")) if v)
        seen = dt.datetime.fromisoformat(e.get("first_seen") or now.date().isoformat())
        items.append(
            "<item>"
            f"<title>{html.escape(e['title'])}</title>"
            f"<link>{html.escape(e['url'])}</link>"
            f"<guid isPermaLink=\"false\">{e['id']}</guid>"
            f"<pubDate>{format_datetime(seen.replace(tzinfo=dt.timezone.utc))}</pubDate>"
            f"<description>{html.escape(body)}</description>"
            + "".join(f"<category>{html.escape(t)}</category>" for t in e.get("topics", []))
            + "</item>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            f"<title>{html.escape(TITLE)}</title><link>{html.escape(BASE_URL)}</link>"
            f"<description>{html.escape(TAGLINE)}</description>"
            f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>"
            + "".join(items) + "</channel></rss>\n")


# --------------------------------------------------------------------------- #
#  HTML
# --------------------------------------------------------------------------- #

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="description" content="__TAGLINE__">
<link rel="alternate" type="application/rss+xml" title="__TITLE__" href="feed.xml">
<style>
:root{--bg:#f6f8f7;--card:#fff;--ink:#16211d;--muted:#5d6b66;--line:#dfe6e3;
--accent:#0f7b6c;--accent-soft:#e3f2ef;--warn:#a35a00;--warn-soft:#fdf1e1;--chip:#eef2f1}
@media (prefers-color-scheme:dark){:root{--bg:#101614;--card:#18211e;--ink:#e6efeb;
--muted:#97a8a2;--line:#2a3632;--accent:#4cc3ad;--accent-soft:#183a33;--warn:#f0a94a;
--warn-soft:#3a2a12;--chip:#22302b}}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
background:var(--bg);color:var(--ink)}
a{color:inherit}
header{padding:32px 20px 8px;max-width:1080px;margin:0 auto}
h1{margin:0 0 4px;font-size:28px;letter-spacing:-.01em}
.tagline{margin:0;color:var(--muted)}
.stats{display:flex;gap:18px;flex-wrap:wrap;margin:14px 0 0;color:var(--muted);font-size:14px}
.stats b{color:var(--ink);font-size:18px;margin-right:4px}
.feeds{margin-left:auto;display:flex;gap:12px}
.feeds a{color:var(--accent);text-decoration:none;font-weight:600}
main{max-width:1080px;margin:0 auto;padding:8px 20px 60px}
.controls{position:sticky;top:0;z-index:2;background:var(--bg);padding:12px 0 10px;
border-bottom:1px solid var(--line);margin-bottom:14px}
.row{display:flex;gap:8px;flex-wrap:wrap}
input[type=search],select{font:inherit;padding:8px 10px;border:1px solid var(--line);
border-radius:8px;background:var(--card);color:var(--ink)}
input[type=search]{flex:1 1 240px}
label.check{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:14px}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
.chip{border:1px solid var(--line);background:var(--chip);color:var(--ink);border-radius:999px;
padding:4px 11px;font:inherit;font-size:13px;cursor:pointer}
.chip[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}
.chip .n{opacity:.65;margin-left:4px}
h2{font-size:15px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);
margin:26px 0 10px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;
display:flex;gap:14px}
.date{flex:0 0 52px;text-align:center;border-radius:8px;background:var(--accent-soft);
color:var(--accent);padding:6px 0;height:fit-content}
.date .m{font-size:12px;text-transform:uppercase;font-weight:700}
.date .d{font-size:22px;font-weight:700;line-height:1.1}
.date.tbd{background:var(--chip);color:var(--muted);font-size:12px;padding:12px 0}
.body{min-width:0;flex:1}
.title{font-weight:650;font-size:16px;text-decoration:none;display:block;overflow-wrap:anywhere}
.title:hover{text-decoration:underline}
.meta{color:var(--muted);font-size:13.5px;margin-top:2px}
.desc{font-size:13.5px;margin:6px 0 0;color:var(--ink);opacity:.85;display:-webkit-box;
-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.tags{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px}
.tag{font-size:12px;background:var(--chip);border-radius:6px;padding:1px 7px;color:var(--muted)}
.tag.fmt{background:var(--accent-soft);color:var(--accent)}
.tag.dl{background:var(--warn-soft);color:var(--warn);font-weight:600}
.tag.live{background:var(--accent);color:#fff}
.actions{margin-top:8px;font-size:12.5px}
.actions a{color:var(--muted)}
.empty{color:var(--muted);padding:30px 0;text-align:center}
footer{color:var(--muted);font-size:13px;max-width:1080px;margin:0 auto;padding:0 20px 40px}
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <p class="tagline">__TAGLINE__</p>
  <div class="stats" id="stats"></div>
</header>
<main>
  <div class="controls">
    <div class="row">
      <input type="search" id="q" placeholder="Search title, place, organizer…" aria-label="Search">
      <select id="country" aria-label="Country"><option value="">All countries</option></select>
      <select id="format" aria-label="Format"><option value="">Any format</option></select>
      <select id="month" aria-label="Month"><option value="">Any month</option></select>
      <label class="check"><input type="checkbox" id="dated"> Dated only</label>
    </div>
    <div class="chips" id="topics" role="group" aria-label="Topics"></div>
  </div>
  <div id="list"></div>
</main>
<footer>
  Last updated __UPDATED__. Collected daily from Devpost, grand-challenge.org, Kaggle, MLH,
  health event listings and web searches, then screened for healthcare and life-science relevance.
  Always check the organizer's page for final dates. Source:
  <a href="https://github.com/pollysoma/hackathon-scout">hackathon-scout</a>.
</footer>
<script id="data" type="application/json">__DATA__</script>
<script>
// "today" comes from the visitor's clock, so statuses stay right between rebuilds
const TODAY = new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
const EVENTS = JSON.parse(document.getElementById('data').textContent)
  .filter(e => !e.start || (e.end || e.start) >= TODAY)
  .map(e => ({...e, status: e.start && e.start <= TODAY ? 'Ongoing' : e.status}));
const $ = s => document.querySelector(s);
const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const state = {topics: new Set()};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const d = iso => new Date(iso + 'T00:00:00');
const fmtDay = iso => { const x = d(iso); return `${x.getDate()} ${MONTHS[x.getMonth()]}`; };
function span(e) {
  if (!e.start) return e.dates || 'Dates to be confirmed';
  const s = d(e.start), en = d(e.end || e.start);
  if (e.start === (e.end || e.start)) return `${fmtDay(e.start)} ${s.getFullYear()}`;
  if (s.getFullYear() !== en.getFullYear()) return `${fmtDay(e.start)} ${s.getFullYear()} – ${fmtDay(e.end)} ${en.getFullYear()}`;
  if (s.getMonth() === en.getMonth()) return `${s.getDate()}–${en.getDate()} ${MONTHS[s.getMonth()]} ${s.getFullYear()}`;
  return `${fmtDay(e.start)} – ${fmtDay(e.end)} ${s.getFullYear()}`;
}
const monthKey = iso => iso.slice(0, 7);
const monthLabel = k => `${MONTHS[+k.slice(5, 7) - 1]} ${k.slice(0, 4)}`;
function daysUntil(iso) { return Math.round((d(iso) - d(TODAY)) / 864e5); }

function count(key) {
  const m = new Map();
  for (const e of EVENTS) for (const v of [].concat(e[key] || [])) m.set(v, (m.get(v) || 0) + 1);
  return [...m].sort((a, b) => b[1] - a[1] || String(a[0]).localeCompare(b[0]));
}
function fillSelect(sel, pairs, label = v => v) {
  for (const [v, n] of pairs) sel.insertAdjacentHTML('beforeend', `<option value="${esc(v)}">${esc(label(v))} (${n})</option>`);
}
fillSelect($('#country'), count('country'));
fillSelect($('#format'), count('format'));
const months = new Map();
for (const e of EVENTS) if (e.start) months.set(monthKey(e.start), (months.get(monthKey(e.start)) || 0) + 1);
fillSelect($('#month'), [...months].sort(), monthLabel);
for (const [t, n] of count('topics')) {
  const b = document.createElement('button');
  b.className = 'chip'; b.type = 'button'; b.setAttribute('aria-pressed', 'false');
  b.innerHTML = `${esc(t)}<span class="n">${n}</span>`;
  b.onclick = () => { state.topics.has(t) ? state.topics.delete(t) : state.topics.add(t);
    b.setAttribute('aria-pressed', state.topics.has(t)); render(); };
  $('#topics').appendChild(b);
}

const dated = EVENTS.filter(e => e.start).length;
const countries = new Set(EVENTS.map(e => e.country).filter(c => c && c !== 'Online')).size;
const newWeek = EVENTS.filter(e => e.first_seen && daysUntil(e.first_seen) >= -7).length;
$('#stats').innerHTML = `<span><b>${EVENTS.length}</b>upcoming</span><span><b>${dated}</b>with dates</span>` +
  `<span><b>${countries}</b>countries</span><span><b>${newWeek}</b>new this week</span>` +
  `<span class="feeds"><a href="events.ics">Calendar feed</a><a href="feed.xml">RSS</a><a href="events.json">JSON</a></span>`;

function gcal(e) {
  const end = d(e.end || e.start); end.setDate(end.getDate() + 1);
  const f = x => x.toISOString().slice(0, 10).replace(/-/g, '');
  const p = new URLSearchParams({action: 'TEMPLATE', text: e.title, dates: `${e.start.replace(/-/g, '')}/${f(end)}`,
    details: e.url, location: e.location || ''});
  return 'https://calendar.google.com/calendar/render?' + p;
}
function card(e) {
  const dateBox = e.start
    ? `<div class="date"><div class="m">${MONTHS[d(e.start).getMonth()]}</div><div class="d">${d(e.start).getDate()}</div></div>`
    : `<div class="date tbd">TBC</div>`;
  const place = e.location || e.country || '';
  const tags = [];
  if (e.status === 'Ongoing') tags.push('<span class="tag live">Happening now</span>');
  if (e.reg_deadline && e.reg_deadline >= TODAY) {
    const n = daysUntil(e.reg_deadline);
    tags.push(`<span class="tag dl">Apply by ${fmtDay(e.reg_deadline)}${n <= 14 ? ` · ${n}d left` : ''}</span>`);
  }
  if (e.format) tags.push(`<span class="tag fmt">${esc(e.format)}</span>`);
  for (const t of e.topics || []) tags.push(`<span class="tag">${esc(t)}</span>`);
  return `<article class="card">${dateBox}<div class="body">
    <a class="title" href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title)}</a>
    <div class="meta">${esc(span(e))}${place ? ' · ' + esc(place) : ''}${e.organizer ? ' · by ' + esc(e.organizer) : ''}</div>
    ${e.description ? `<p class="desc">${esc(e.description)}</p>` : ''}
    <div class="tags">${tags.join('')}</div>
    <div class="actions">${e.start ? `<a href="${esc(gcal(e))}" target="_blank" rel="noopener">Add to Google Calendar</a> · ` : ''}via ${esc(e.source || 'web')}</div>
  </div></article>`;
}

function render() {
  const q = $('#q').value.trim().toLowerCase(), c = $('#country').value, f = $('#format').value,
        m = $('#month').value, onlyDated = $('#dated').checked;
  const shown = EVENTS.filter(e =>
    (!q || [e.title, e.location, e.country, e.organizer, e.description, ...(e.topics || [])].join(' ').toLowerCase().includes(q)) &&
    (!c || e.country === c) && (!f || e.format === f) && (!m || (e.start && monthKey(e.start) === m)) &&
    (!onlyDated || e.start) && [...state.topics].every(t => (e.topics || []).includes(t)));
  const groups = new Map();
  for (const e of shown) {
    const k = e.start ? (e.start < TODAY ? 'now' : monthKey(e.start)) : 'tbc';
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(e);
  }
  const order = [...groups.keys()].sort((a, b) => (a === 'now' ? -1 : b === 'now' ? 1 : a === 'tbc' ? 1 : b === 'tbc' ? -1 : a.localeCompare(b)));
  $('#list').innerHTML = shown.length ? order.map(k =>
    `<h2>${k === 'now' ? 'Happening now' : k === 'tbc' ? 'Dates to be confirmed' : monthLabel(k)} · ${groups.get(k).length}</h2>` +
    `<div class="grid">${groups.get(k).map(card).join('')}</div>`).join('')
    : `<p class="empty">${EVENTS.length ? 'No events match these filters.' : 'The list is being refreshed. Check back after the next daily scan.'}</p>`;
  const p = new URLSearchParams();
  if (q) p.set('q', q); if (c) p.set('country', c); if (f) p.set('format', f); if (m) p.set('month', m);
  if (state.topics.size) p.set('topics', [...state.topics].join('|'));
  history.replaceState(null, '', p.toString() ? '?' + p : location.pathname);
}
// restore filters from the URL, so a filtered view can be shared as a link
const init = new URLSearchParams(location.search);
$('#q').value = init.get('q') || '';
for (const k of ['country', 'format', 'month']) if (init.get(k)) $('#' + k).value = init.get(k);
for (const t of (init.get('topics') || '').split('|').filter(Boolean)) {
  state.topics.add(t);
  for (const b of document.querySelectorAll('.chip')) if (b.firstChild.textContent === t) b.setAttribute('aria-pressed', 'true');
}
for (const el of ['#q', '#country', '#format', '#month', '#dated']) $(el).addEventListener('input', render);
render();
</script>
</body>
</html>
"""


def build_html(events: list[dict], now: dt.datetime) -> str:
    data = json.dumps(events, ensure_ascii=False).replace("</", "<\\/")
    return (PAGE.replace("__TITLE__", html.escape(TITLE))
            .replace("__TAGLINE__", html.escape(TAGLINE))
            .replace("__UPDATED__", now.strftime("%d %b %Y, %H:%M UTC"))
            .replace("__DATA__", data))


def main() -> None:
    today = dt.date.today()
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    events = public_events(today)
    # unchanged list and page template -> leave the files alone (no daily
    # no-op commits just because the timestamp moved)
    version = hashlib.sha1((PAGE + TITLE + TAGLINE + BASE_URL).encode()).hexdigest()[:12]
    try:
        old = json.loads((OUT / "events.json").read_text(encoding="utf-8"))
        if (old.get("events") == events and old.get("site_version") == version
                and (OUT / "index.html").exists()):
            print(f"site: {len(events)} events, unchanged")
            return
    except Exception:
        pass
    OUT.mkdir(exist_ok=True)
    (OUT / "index.html").write_text(build_html(events, now), encoding="utf-8")
    (OUT / "events.json").write_text(json.dumps(
        {"generated": now.isoformat(), "site_version": version, "events": events},
        indent=1, ensure_ascii=False),
        encoding="utf-8")
    (OUT / "events.ics").write_text(build_ics(events, now), encoding="utf-8", newline="")
    (OUT / "feed.xml").write_text(build_rss(events, now), encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"site: {len(events)} events -> {OUT}/")


if __name__ == "__main__":
    main()
