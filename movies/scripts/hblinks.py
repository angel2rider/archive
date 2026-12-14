#!/usr/bin/env python3
"""
hblinks.py - the HUBLinks archive: a title -> download-link index of ~40k releases.

hblinks.lol is a WordPress site that mirrors the HDHub4u / HubCloud release
catalogue. Two things make it the best index we have:

  * it is a real WP install, so the whole catalogue is enumerable through the
    REST API (`/wp-json/wp/v2/posts`, ~19.8k pages of 100) instead of scraping
    one movie page per title;
  * each archive page carries the **hubcloud.mov/drive/<id>** link in plain HTML,
    so the greenmotors/`?id=` obfuscation step of the 4KHDHub pages is skipped
    entirely.

So the pipeline per film becomes: index row -> archive page (1 GET) ->
hubcloud.resolve (2 GETs) -> signed R2 file URL.

Titles look like "Thunderbolts* (2025) 1080p 10Bit", so title, year, quality and
a 10-bit flag are parsed out at crawl time and used for matching.

    hblinks.py --crawl              # (re)build the local index in queue.db
    hblinks.py --search "thunderbolts 2025"
    hblinks.py --links https://hblinks.lol/archives/96065
"""

from __future__ import annotations

import argparse
import html as htmlmod
import json
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from curl_cffi import requests as http

BASE = "https://hblinks.lol"
DB = Path(__file__).resolve().parent.parent / "queue.db"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/158.0.0.0 Safari/537.36")
PER_PAGE = 100

TITLE_RE = re.compile(r"^(?P<title>.*?)\s*\((?P<year>(?:19|20)\d{2})\)\s*(?P<rest>.*)$", re.S)
QUAL_RE = re.compile(r"\b(2160p|1080p|720p|480p|4k)\b", re.I)
HUB_RE = re.compile(r"https://hubcloud\.[a-z]+/drive/[A-Za-z0-9]+", re.I)
DRIVE_RE = re.compile(r"https://hubdrive\.[a-z]+/file/\d+", re.I)
CDN_RE = re.compile(r"https://hubcdn\.[a-z]+/file/[A-Za-z0-9]+", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS hblinks(
    id INTEGER PRIMARY KEY,          -- wordpress post id
    title TEXT NOT NULL,             -- raw post title, e.g. "Thunderbolts* (2025) 1080p 10Bit"
    name TEXT,                       -- the film name with the year stripped
    year INTEGER,
    quality TEXT,
    tenbit INTEGER DEFAULT 0,
    link TEXT NOT NULL,
    published TEXT,
    crawled_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_hb_name ON hblinks(name);
CREATE INDEX IF NOT EXISTS idx_hb_year ON hblinks(year);
CREATE INDEX IF NOT EXISTS idx_hb_quality ON hblinks(quality);
"""


def db():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def parse_title(raw: str) -> dict:
    """'Thunderbolts* (2025) 1080p 10Bit' -> name/year/quality/tenbit."""
    t = htmlmod.unescape(re.sub(r"<[^>]+>", "", raw or "")).strip()
    t = re.sub(r"\s+", " ", t)
    m = TITLE_RE.search(t)
    name = (m.group("title") if m else t).strip(" -*–")
    year = int(m.group("year")) if m else None
    rest = (m.group("rest") if m else "")
    q = QUAL_RE.search(t)
    return {"name": name, "year": year,
            "quality": (q.group(1).lower().replace("4k", "2160p") if q else None),
            "tenbit": 1 if re.search(r"10\s*bit|10bit", rest or t, re.I) else 0}


# --------------------------------------------------------------------------- index
def _page(n: int) -> list[dict]:
    url = (f"{BASE}/wp-json/wp/v2/posts?per_page={PER_PAGE}&page={n}"
           "&_fields=id,title,link,date&orderby=id&order=desc")
    for attempt in range(3):
        try:
            r = http.get(url, impersonate="chrome", timeout=45,
                         headers={"User-Agent": UA})
            if r.status_code == 400:      # past the last page
                return []
            if r.status_code != 200:
                time.sleep(1 + attempt)
                continue
            return r.json()
        except Exception:
            time.sleep(1 + attempt)
    return []


def crawl(pages: int | None = None, workers: int = 6, verbose: bool = True) -> dict:
    t0 = time.time()
    r = http.get(f"{BASE}/wp-json/wp/v2/posts?per_page=1&_fields=id", impersonate="chrome",
                 timeout=45, headers={"User-Agent": UA})
    total = int(r.headers.get("X-WP-Total") or 0)
    # NB: X-WP-TotalPages is computed with the *requested* per_page, so asking with
    # per_page=1 reports one page per post. Derive the real count from the total.
    total_pages = max(1, -(-total // PER_PAGE))
    if pages:
        total_pages = min(total_pages, pages)
    if verbose:
        print(f"index: {total} posts across {total_pages} pages")

    with db() as c:
        known = {row[0] for row in c.execute("SELECT id FROM hblinks")}
    todo = [n for n in range(1, total_pages + 1)]

    rows, seen, done = [], set(), 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_page, n): n for n in todo}
        for f in as_completed(futs):
            posts = f.result() or []
            done += 1
            for p in posts:
                pid = p.get("id")
                if pid in seen:
                    continue
                seen.add(pid)
                raw = (p.get("title") or {}).get("rendered", "")
                meta = parse_title(raw)
                rows.append((pid, re.sub(r"\s+", " ", htmlmod.unescape(
                    re.sub(r"<[^>]+>", "", raw))).strip(), meta["name"], meta["year"],
                    meta["quality"], meta["tenbit"], p.get("link", ""), p.get("date"),
                    int(time.time())))
            if verbose and done % 20 == 0:
                print(f"  {done}/{len(todo)} pages, {len(rows)} rows, "
                      f"{len(rows) - len(known)} new")

    with db() as c:
        before = c.execute("SELECT COUNT(*) FROM hblinks").fetchone()[0]
        c.executemany(
            "INSERT INTO hblinks(id,title,name,year,quality,tenbit,link,published,crawled_at) "
            "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "title=excluded.title, name=excluded.name, year=excluded.year, "
            "quality=excluded.quality, tenbit=excluded.tenbit, link=excluded.link",
            rows)
        c.commit()
        after = c.execute("SELECT COUNT(*) FROM hblinks").fetchone()[0]
    out = {"posts": total, "pages": len(todo), "rows": len(rows), "before": before,
           "after": after, "seconds": round(time.time() - t0, 1)}
    if verbose:
        print(json.dumps(out, indent=1))
    return out


# --------------------------------------------------------------------------- query
def search(query: str, limit: int = 20) -> list[dict]:
    from urllib.parse import quote as _q
    r = http.get(f"{BASE}/wp-json/wp/v2/search?search={_q(query)}&per_page={limit}",
                 impersonate="chrome", timeout=30, headers={"User-Agent": UA})
    if r.status_code != 200:
        return []
    out = []
    for i in r.json():
        meta = parse_title(i.get("title", ""))
        out.append({"title": meta["name"], "year": meta["year"], "quality": meta["quality"],
                    "tenbit": meta["tenbit"], "link": i.get("url", "")})
    return out


def local_matches(name: str, year: int | None, quality: str | None = None,
                  tenbit: int | None = None, limit: int = 8) -> list[dict]:
    """Best local index rows for a film, preferring exact year + quality."""
    sql = "SELECT * FROM hblinks WHERE lower(name) LIKE ? "
    args: list = [f"%{name.lower()}%"]
    if year:
        sql += "AND year=? "
        args.append(year)
    if quality:
        sql += "AND quality=? "
        args.append(quality)
    if tenbit is not None:
        sql += "AND tenbit=? "
        args.append(tenbit)
    qorder = ("ORDER BY CASE quality WHEN '2160p' THEN 0 WHEN '1080p' THEN 1 "
              "WHEN '720p' THEN 2 ELSE 3 END")
    sql += qorder + " LIMIT ?"
    args.append(limit)
    with db() as c:
        return [dict(r) for r in c.execute(sql, args)]


def archive_links(archive_url: str) -> dict:
    """The hub links an archive page publishes (no timers, no JS)."""
    r = http.get(archive_url, impersonate="chrome", timeout=40,
                 headers={"User-Agent": UA, "Referer": BASE + "/"})
    if r.status_code != 200:
        return {"error": f"http_{r.status_code}", "archive": archive_url}
    t = r.text
    tm = re.search(r"<title[^>]*>(.*?)</title>", t, re.S | re.I)
    return {"archive": archive_url,
            "title": re.sub(r"\s+", " ", htmlmod.unescape(tm.group(1))).strip() if tm else "",
            "hubcloud": list(dict.fromkeys(HUB_RE.findall(t))),
            "hubdrive": list(dict.fromkeys(DRIVE_RE.findall(t))),
            "hubcdn": list(dict.fromkeys(CDN_RE.findall(t)))}


def stats() -> dict:
    with db() as c:
        total = c.execute("SELECT COUNT(*) FROM hblinks").fetchone()[0]
        years = c.execute("SELECT COUNT(DISTINCT year) FROM hblinks WHERE year IS NOT NULL").fetchone()[0]
        top = c.execute("SELECT quality, COUNT(*) n FROM hblinks GROUP BY quality "
                        "ORDER BY n DESC LIMIT 6").fetchall()
        recent = c.execute("SELECT MAX(year) FROM hblinks").fetchone()[0]
    return {"indexed": total, "distinct_years": years, "max_year": recent,
            "by_quality": {r["quality"] or "?": r["n"] for r in top}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--crawl", action="store_true")
    ap.add_argument("--pages", type=int, default=None, help="limit pages (debug)")
    ap.add_argument("--search")
    ap.add_argument("--links")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()

    if a.crawl:
        crawl(a.pages, a.workers)
        print(json.dumps(stats(), indent=1))
    if a.search:
        for row in search(a.search):
            print(f"  {row['year']} {row['quality'] or '?':>6} {'10bit' if row['tenbit'] else '     '} "
                  f"{row['title'][:44]:46s} {row['link']}")
    if a.links:
        print(json.dumps(archive_links(a.links), indent=1)[:1500])
    if a.stats:
        print(json.dumps(stats(), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
