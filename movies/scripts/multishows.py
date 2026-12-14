#!/usr/bin/env python3
"""
multishows.py - a second DDL source, resolved with gdflix.py / hubcloud.py.

multishows.top answers plain HTTP (no Cloudflare interstitial), which makes it the
cheapest site to add after 4KHDHub:

    /search/<query>            -> server-rendered result cards
    /movie/<slug>              -> the release page
    ...                        -> anchors to gdlink.dev/file/<id>  (10 on Thunderbolts)
                                  and hubcloud.one/drive/<id>      (4)

`gdlink.dev` is a redirector into GDFlix, so those anchors mint a direct Google URL
through gdflix.py with an empty captcha token. `hubcloud.one` is the same HubCloud
family hubcloud.py already resolves.

Quality and size live in the anchor text ("1080p", "720p", "4.2GB"), not in the URL,
so anchors are parsed as (label, url) pairs and the label is kept for matching.

    multishows.py --search "thunderbolts 2025"
    multishows.py --links https://multishows.top/movie/thunderbolts
    multishows.py --resolve "thunderbolts 2025" --quality 1080p
"""

from __future__ import annotations

import argparse
import html as htmlmod
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

from curl_cffi import requests as http

sys.path.insert(0, str(Path(__file__).resolve().parent))

BASE = "https://multishows.top"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/158.0.0.0 Safari/537.36")

GLINK_RE = re.compile(r"https://gdlink\.dev/file/[A-Za-z0-9]+")
HUBCLOUD_RE = re.compile(r"https://hubcloud\.[a-z]+/drive/[A-Za-z0-9]+")
HUBDRIVE_RE = re.compile(r"https://hubdrive\.[a-z]+/file/\d+")
ANCHOR_RE = re.compile(r"<a\s+([^>]*?)href=[\"']([^\"']+)[\"']([^>]*)>(.*?)</a>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")
QUAL_RE = re.compile(r"\b(2160p|1080p|720p|480p|4k)\b", re.I)
SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(GB|MB)\b", re.I)


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(TAG_RE.sub(" ", s))).strip()


def _session() -> http.Session:
    s = http.Session(impersonate="chrome")
    s.headers.update({"User-Agent": UA})
    return s


def search(query: str, session: http.Session | None = None) -> list[dict]:
    """`/browse?search=` is server-rendered (the /search/ page is client-side);

    it emits ~22 /movie/ anchors for a normal query, so no browser is needed."""
    s = session or _session()
    r = s.get(f"{BASE}/browse?search={quote(query)}", timeout=45)
    if r.status_code != 200:
        r = s.get(f"{BASE}/search/{quote(query)}", timeout=40)
    if r.status_code != 200:
        return []
    out, seen = [], set()
    for m in ANCHOR_RE.finditer(r.text):
        href = urljoin(BASE, m.group(2))
        if "/movie/" not in href or href in seen:
            continue
        seen.add(href)
        out.append({"title": clean(m.group(4))[:90], "url": href})
    return out


def page_links(movie_url: str, session: http.Session | None = None) -> dict:
    """Every host link on a release page, with the surrounding label."""
    s = session or _session()
    r = s.get(movie_url, timeout=45)
    if r.status_code != 200:
        return {"error": f"http_{r.status_code}"}
    html = r.text
    title = clean(re.search(r"<title[^>]*>(.*?)</title>", html, re.S).group(1)) \
        if re.search(r"<title[^>]*>(.*?)</title>", html, re.S) else ""

    links, seen = [], set()
    for m in ANCHOR_RE.finditer(html):
        href = m.group(2).strip()
        if not GLINK_RE.fullmatch(href) and not HUBCLOUD_RE.fullmatch(href) \
                and not HUBDRIVE_RE.fullmatch(href):
            continue
        if href in seen:
            continue
        seen.add(href)
        label = clean(m.group(4))
        # the label usually sits in a nearby row; fall back to the page title
        q = QUAL_RE.search(label)
        size = SIZE_RE.search(label)
        links.append({
            "label": label[:80],
            "url": href,
            "kind": "gdflix" if "gdlink" in href or "gdflix" in href else "hubcloud",
            "quality": (q.group(1).lower().replace("4k", "2160p") if q else None),
            "size_text": f"{size.group(1)} {size.group(2)}" if size else None,
        })
    return {"title": title, "movie_url": movie_url, "links": links}


def resolve(link: dict, session: http.Session | None = None) -> dict:
    """Turn one host link into a direct URL using the shared resolvers."""
    s = session or _session()
    if link["kind"] == "gdflix":
        import gdflix
        res = gdflix.resolve(link["url"], s)
        return {**link, "direct_url": res["direct_url"], "host": res["host"],
                "delivery": "google_stream"}
    import hubcloud
    res = hubcloud.resolve(link["url"])
    d = res.as_dict() if hasattr(res, "as_dict") else dict(res)
    return {**link, "direct_url": d.get("direct_url"), "host": d.get("host"),
            "size_bytes": d.get("size"), "filename": d.get("filename")}


def sitemap(session: http.Session | None = None, workers: int = 8) -> list[dict]:
    """All /movie/ URLs from the sitemap index - the site's own catalogue."""
    from concurrent.futures import ThreadPoolExecutor
    s = session or _session()
    idx = s.get(f"{BASE}/sitemap.xml", timeout=40).text
    subs = [u for u in re.findall(r"<loc>(.*?)</loc>", idx) if "post" in u or "main" in u]

    def grab(u):
        try:
            return re.findall(r"<loc>(.*?/movie/.*?)</loc>", s.get(u, timeout=45).text)
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=workers) as ex:
        parts = list(ex.map(grab, subs))
    urls = sorted({u.rstrip("/") for p in parts for u in p})
    return [{"slug": u.rsplit("/", 1)[-1], "url": u} for u in urls]


def store_sitemap(rows: list[dict]) -> int:
    import sqlite3
    c = sqlite3.connect(Path(__file__).resolve().parent.parent / "queue.db", timeout=60)
    c.execute("CREATE TABLE IF NOT EXISTS ms_movies(slug TEXT PRIMARY KEY, url TEXT, "
              "title TEXT, year INTEGER, fetched_at INTEGER)")
    now = int(time.time())
    n = 0
    for r in rows:
        # slugs carry no year, so recover it when the slug ends in one
        m = re.search(r"-(19|20)(\d{2})$", r["slug"])
        year = int(m.group(1) + m.group(2)) if m else None
        title = re.sub(r"-(19|20)\d{2}$", "", r["slug"]).replace("-", " ")
        c.execute("INSERT OR REPLACE INTO ms_movies(slug,url,title,year,fetched_at) "
                  "VALUES(?,?,?,?,?)", (r["slug"], r["url"], title, year, now))
        n += 1
    c.commit()
    c.close()
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--search")
    ap.add_argument("--links")
    ap.add_argument("--resolve")
    ap.add_argument("--quality", default=None)
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--sitemap", action="store_true", help="crawl the sitemap into queue.db")
    a = ap.parse_args()

    if a.sitemap:
        rows = sitemap()
        n = store_sitemap(rows)
        print(f"sitemap: {len(rows)} movie urls ({n} stored in queue.db ms_movies)")
        if not (a.search or a.links or a.resolve):
            return 0
    if a.search:
        for row in search(a.search)[:12]:
            print(f"  {row['title'][:56]:58s} {row['url']}")
    elif a.links:
        d = page_links(a.links)
        print(f"{d.get('title', '')[:70]}  ({len(d.get('links') or [])} links)")
        for l in (d.get("links") or [])[:20]:
            print(f"  {l['kind']:8s} {str(l['quality']):>6} {str(l['size_text']):>10} "
                  f"{l['url'][:64]}  {l['label'][:34]}")
    elif a.resolve:
        hits = search(a.resolve)
        if not hits:
            print("no search hits")
            return 2
        best = hits[0]
        print(f"film: {best['title'][:60]}  {best['url']}")
        d = page_links(best["url"])
        links = d.get("links") or []
        if a.quality:
            links = ([l for l in links if l["quality"] == a.quality]
                     or [l for l in links if l["quality"]])
        done = 0
        for l in links:
            try:
                r = resolve(l)
            except Exception as e:
                print(f"  {l['kind']:8s} {str(l['quality']):>6} FAIL {str(e)[:60]}")
                continue
            print(f"  {l['kind']:8s} {str(l['quality']):>6} OK  {r['direct_url'][:88]}")
            done += 1
            if done >= a.limit:
                break
        return 0 if done else 3
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
