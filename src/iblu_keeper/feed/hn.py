"""Hacker News as a feed source — the official search API, no key, no cost.

A day there is about 1,100 stories (measured 2026-12-30). Everything with at
least `MIN_POINTS` is taken: one point is the author's own, so two means one
other person thought it worth a click. The first pass does the real filtering.

The search API returns at most 1,000 results for one query, so a day is read
in slices of a few hours.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests

API = "https://hn.algolia.com/api/v1/search_by_date"
SOURCE = "hn"
MIN_POINTS = 2
SLICE = timedelta(hours=4)
PAGE = 1000
TIMEOUT = 30


def to_candidate(hit: dict) -> dict | None:
    """One search hit as a candidate row, or None when it has no title."""
    title = (hit.get("title") or "").strip()
    ref = str(hit.get("objectID") or "").strip()
    if not title or not ref:
        return None
    url = (hit.get("url") or "").strip() or f"https://news.ycombinator.com/item?id={ref}"
    tags = hit.get("_tags") or []
    kind = "show" if "show_hn" in tags else "ask" if "ask_hn" in tags else "link"
    created = hit.get("created_at_i")
    return {
        "source": SOURCE,
        "source_ref": ref,
        "url": url,
        "author": hit.get("author"),
        "title": title,
        # Only what the author wrote on Hacker News itself. A linked article
        # is fetched later, and only for what survives the first pass.
        "body": (hit.get("story_text") or "").strip(),
        "published_at": datetime.fromtimestamp(created, timezone.utc) if created else None,
        "meta": {
            "kind": kind,
            "points": hit.get("points") or 0,
            "comments": hit.get("num_comments") or 0,
            "domain": urlparse(url).netloc.removeprefix("www."),
            "discussion": f"https://news.ycombinator.com/item?id={ref}",
        },
    }


def slices(since: datetime, until: datetime) -> list[tuple[datetime, datetime]]:
    out = []
    start = since
    while start < until:
        end = min(start + SLICE, until)
        out.append((start, end))
        start = end
    return out


def collect(since: datetime, until: datetime, *, get=requests.get) -> tuple[list[dict], dict]:
    """Every story published in [since, until) with enough points.

    Returns the candidates and the counts the measurement reports: how many
    stories existed at all, so the intake's width is a number and not a claim.
    """
    found: dict[str, dict] = {}
    total_seen = 0
    for start, end in slices(since, until):
        window = f"created_at_i>={int(start.timestamp())},created_at_i<{int(end.timestamp())}"
        everything = get(API, params={"tags": "story", "hitsPerPage": 0,
                                      "numericFilters": window}, timeout=TIMEOUT)
        everything.raise_for_status()
        total_seen += int(everything.json().get("nbHits") or 0)

        response = get(API, params={
            "tags": "story", "hitsPerPage": PAGE,
            "numericFilters": f"{window},points>={MIN_POINTS}",
        }, timeout=TIMEOUT)
        response.raise_for_status()
        data = response.json()
        if int(data.get("nbHits") or 0) > PAGE:
            # Never a silent cap: a slice this busy would under-count the day.
            raise RuntimeError(
                f"Hacker News returned {data['nbHits']} stories for one {SLICE} slice; "
                f"only {PAGE} can be read. Shorten SLICE."
            )
        for hit in data.get("hits") or []:
            candidate = to_candidate(hit)
            if candidate:
                found[candidate["source_ref"]] = candidate
    return list(found.values()), {"published": total_seen, "taken": len(found)}
