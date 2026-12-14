#!/usr/bin/env python3
"""
lightdl.py - crawl the open directory that backs the lightdl/sermoviedown host.

`dl11.sermoviedown.pw` serves a plain nginx autoindex (fancy-index themed, but still an
autoindex). Nothing is gated: no cipher, no cookie, no token, no JS. The tree is

    /Movies/<year>/<Film.Name>/<file>.mkv|.mp4|.srt        (+ occasional subfolders)

so the whole catalogue can be enumerated with GETs, and every entry is already a direct
download URL. This is the cheapest source found so far - one request per film.

The listing gives file size and mtime, which is what the planner needs to prefer small
encodes (a 1080p x265 PSA is ~1.5-2 GB, a remux is 20-50 GB).

    lightdl.py --crawl            # index every year into queue.db
    lightdl.py --stats
    lightdl.py --film "Thunderbolts"
"""

from __future__ import annotations

import argparse
import html as htmlmod
import json
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, unquote, urljoin

from curl_cffi import requests as http

DB = Path(__file__).resolve().parent.parent / "queue.db"
ROOTS = [f"https://dl{n}.sermoviedown.pw" for n in (11, 12, 2, 3, 4, 5)]  # live shards;
          # they are NOT mirrors - dl11 and dl12 share only 2 of 135 films, so all are crawled
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/158.0.0.0 Safari/537.36")

DIR_RE = re.compile(r'href="([^"?/][^"]*?)/"')
FILE_RE = re.compile(r'href="([^"?]+\.(?:mkv|mp4|avi|webm))"', re.I)
QUAL_RE = re.compile(r"\b(2160p|1080p|720p|480p|4k)\b", re.I)
SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([KMG])i?B", re.I)


def session() -> http.Session:
    s = http.Session(impersonate="chrome")
    s.headers.update({"User-Agent": UA})
    return s


def _get(s: http.Session, url: str) -> str:
    try:
        r = s.get(url, timeout=45)
        return r.text if r.status_code == 200 else ""
    except Exception:
        return ""


def parse_rows(page: str) -> list[dict]:
    """Autoindex rows carry the size next to the name; pair them up positionally."""
    out = []
    for line in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        m = FILE_RE.search(line)
        if not m:
            continue
        size = None
        sm = SIZE_RE.search(re.sub(r"<[^>]+>", " ", line))
        if sm:
            mult = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[sm.group(2).upper()]
            size = int(float(sm.group(1)) * mult)
        out.append({"file": unquote(m.group(1)), "size_bytes": size or 0})
    return out


def crawl_year(s: http.Session, root: str, year: str) -> list[dict]:
    listing = _get(s, f"{root}/Movies/{year}/")
    films = [d for d in DIR_RE.findall(listing) if d not in ("..", "../")]
    rows = []
    for film in films:
        base = f"{root}/Movies/{year}/{quote(film)}/"
        page = _get(s, base)
        files = parse_rows(page)
        if not files:
            # some films nest one level (Soft/, HD/)
            for sub in DIR_RE.findall(page):
                if sub in ("..", "../"):
                    continue
                for f in parse_rows(_get(s, base + quote(sub) + "/")):
                    f["url"] = base + quote(sub) + "/" + quote(f["file"])
                    rows.append({**f, "film": unquote(film), "year": year, "root": root})
            continue
        for f in files:
            rows.append({**f, "url": base + quote(f["file"]),
                         "film": unquote(film), "year": year, "root": root})
    return rows


def crawl(workers: int = 6) -> list[dict]:
    s = session()
    out = []
    for root in ROOTS:
        years = sorted(set(re.findall(r'href="(\d{4})/"', _get(s, f"{root}/Movies/"))))
        if not years:
            continue
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for part in ex.map(lambda y: crawl_year(s, root, y), years):
                out.extend(part)
    return out


def store(rows: list[dict]) -> int:
    c = sqlite3.connect(DB, timeout=90)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS lightdl(
                   url TEXT PRIMARY KEY, film TEXT, year TEXT, file TEXT,
                   size_bytes INTEGER, quality TEXT, crawled_at INTEGER)""")
    now = int(time.time())
    n = 0
    for r in rows:
        q = QUAL_RE.search(r["file"])
        c.execute("INSERT OR REPLACE INTO lightdl(url,film,year,file,size_bytes,quality,crawled_at)"
                  " VALUES(?,?,?,?,?,?,?)",
                  (r["url"], r["film"], r["year"], r["file"], r["size_bytes"],
                   (q.group(1).lower().replace("4k", "2160p") if q else None), now))
        n += 1
    c.commit()
    c.close()
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--crawl", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--film")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    if a.crawl:
        t0 = time.time()
        rows = crawl(a.workers)
        n = store(rows)
        gb = sum(r["size_bytes"] for r in rows) / 2 ** 30
        print(json.dumps({"indexed": n, "size_tb": round(gb / 1024, 2),
                          "seconds": round(time.time() - t0, 1)}, indent=1))
    if a.stats or not (a.crawl or a.film):
        c = sqlite3.connect(DB)
        tot, gb = c.execute("select count(*), sum(size_bytes) from lightdl").fetchone()
        films = c.execute("select count(distinct film) from lightdl").fetchone()[0]
        print(f"lightdl: {tot} files, {films} films, {(gb or 0) / 2 ** 30:.0f} GiB")
        for q, n in c.execute("select quality, count(*) from lightdl group by quality "
                              "order by 2 desc"):
            print(f"  {str(q):8s} {n}")
    if a.film:
        c = sqlite3.connect(DB)
        for u, sz, q in c.execute("select url, size_bytes, quality from lightdl "
                                  "where film like ? order by size_bytes", (f"%{a.film}%",)):
            print(f"  {str(q):7s} {sz / 2**30:6.2f} GiB  {u}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
