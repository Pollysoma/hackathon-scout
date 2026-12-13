"""Event-page enrichment — visit an event's own page and read structured data.

Most hits from web sweeps and listing pages arrive with a title and a link
only: no dates, no place. Event platforms (Eventbrite, lu.ma, Meetup, many
university and organizer sites, WordPress event plugins...) embed a
schema.org `Event` object as JSON-LD for search engines. Reading it gives us
reliable start/end dates, city/country, online vs. in-person, organizer and a
short description, without any per-site scraping code.

Fallback when there is no JSON-LD: the OpenGraph / meta description (used by
the relevance filter and shown on the site). We deliberately don't guess
dates from <time> tags: on blogs and news pages those are publish dates.

Everything is best-effort: a failed fetch or odd markup just returns {}.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

import requests
from bs4 import BeautifulSoup

from parser import country_from_location

_EVENT_TYPES = {"event", "hackathon", "educationevent", "businessevent",
                "socialevent", "exhibitionevent", "courseinstance", "festival"}


def _iso_date(value: Any) -> str | None:
    """'2027-03-12T09:00:00+01:00' -> '2027-03-12'; junk -> None."""
    if not isinstance(value, str):
        return None
    m = re.match(r"\s*(20\d{2})-(\d{2})-(\d{2})", value)
    if not m:
        return None
    try:
        return dt.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return None


def _types(node: dict) -> set[str]:
    t = node.get("@type")
    if isinstance(t, str):
        t = [t]
    return {str(x).lower() for x in (t or [])}


def _walk(data: Any):
    """Yield every dict in a JSON-LD blob (handles @graph, lists, nesting)."""
    if isinstance(data, dict):
        yield data
        for v in data.values():
            if isinstance(v, (dict, list)):
                yield from _walk(v)
    elif isinstance(data, list):
        for item in data:
            yield from _walk(item)


def _text(v: Any) -> str:
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, dict):
        return _text(v.get("name") or v.get("@value") or "")
    if isinstance(v, list) and v:
        return _text(v[0])
    return ""


def _place(loc: Any) -> tuple[str, str, bool]:
    """schema.org location -> (location label, country, is_online)."""
    online = False
    label, country = "", ""
    for node in (loc if isinstance(loc, list) else [loc]):
        if not isinstance(node, dict):
            if isinstance(node, str) and node.strip():
                label = label or node.strip()
            continue
        if "virtuallocation" in _types(node):
            online = True
            continue
        addr = node.get("address")
        if isinstance(addr, dict):
            city = _text(addr.get("addressLocality"))
            ctry = _text(addr.get("addressCountry"))
            parts = [p for p in (city, ctry) if p]
            if parts and not label:
                label = ", ".join(parts)
            if ctry and not country:
                country = country_from_location(f"x, {ctry}") or ctry
        elif isinstance(addr, str) and addr.strip() and not label:
            label = addr.strip()
        if not label:
            label = _text(node.get("name"))
    if label and not country:
        country = country_from_location(label)
    return label[:120], country, online


def _attendance(node: dict, online_loc: bool, has_physical: bool) -> str:
    mode = str(node.get("eventAttendanceMode") or "").lower()
    if "mixed" in mode or (online_loc and has_physical):
        return "Hybrid"
    if "online" in mode or (online_loc and not has_physical):
        return "Online"
    if "offline" in mode or has_physical:
        return "In person"
    return ""


def parse_html(html: str) -> dict:
    """Extract event facts from a page's HTML. Pure function (no network)."""
    soup = BeautifulSoup(html, "html.parser")
    out: dict = {}

    for script in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except Exception:
            continue
        for node in _walk(data):
            if not (_types(node) & _EVENT_TYPES) or not node.get("startDate"):
                continue
            start, end = _iso_date(node.get("startDate")), _iso_date(node.get("endDate"))
            if not start:
                continue
            label, country, online = _place(node.get("location"))
            out["start"] = start
            if end and end >= start:
                out["end"] = end
            if label:
                out["location"] = label
            fmt = _attendance(node, online, bool(label))
            if fmt == "Online" and not label:
                out["location"] = "Online"
                country = country or "Online"
            if country:
                out["country"] = country
            if fmt:
                out["format"] = fmt
            org = _text(node.get("organizer"))
            if org:
                out["organizer"] = org[:100]
            desc = _text(node.get("description"))
            if desc:
                out["description"] = re.sub(r"\s+", " ", BeautifulSoup(desc, "html.parser")
                                            .get_text(" "))[:400]
            break
        if "start" in out:
            break

    if "description" not in out:
        meta = (soup.find("meta", attrs={"property": "og:description"})
                or soup.find("meta", attrs={"name": "description"}))
        if meta and meta.get("content"):
            out["description"] = re.sub(r"\s+", " ", meta["content"]).strip()[:400]

    return out


def fetch(url: str, headers: dict, timeout: int = 20) -> dict:
    """Fetch an event page and parse it; {} on any failure."""
    try:
        r = requests.get(url, headers=headers, timeout=timeout)
        if r.status_code != 200 or "html" not in r.headers.get("Content-Type", "html"):
            return {}
        return parse_html(r.text[:2_000_000])
    except Exception:
        return {}
