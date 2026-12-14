#!/usr/bin/env python3
"""
catalog_index.py - pull the a.111477.xyz movie index into queue.db.

The whole catalogue is one 11 MB autoindex page, so this is a single fetch and a
bulk upsert: movie folders become rows in `movies` (title, page_url) ready for
the queue downloader. Directory sizes are "-" here; real sizes only exist on the
movie pages, so we leave them 0 and let the queue fill them in lazily.

    catalog_index.py            # refresh index, report counts
    catalog_index.py --stats    # just report what is stored
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import time
from pathlib import Path

from curl_cffi import requests as http

INDEX = "https://a.111477.xyz/movies/"
DB = Path(__file__).resolve().parent.parent / "queue.db"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/158.0.0.0 Safari/537.36")

ROW_RE = re.compile(r'<tr data-entry="true" data-name="([^"]*)" data-url="([^"]*)"')


def rows(db: Path) -> int:
    with sqlite3.connect(db) as c:
        return c.execute("SELECT COUNT(*) FROM movies").fetchone()[0]


def refresh(db: Path = DB, verbose: bool = True) -> dict:
    t0 = time.time()
    r = http.get(INDEX, impersonate="chrome", timeout=90,
                 headers={"User-Agent": UA})
    if r.status_code != 200:
        raise RuntimeError(f"index_http_{r.status_code}")
    entries = []
    for name, url in ROW_RE.findall(r.text):
        name = re.sub(r"\s+", " ", name).strip()
        if not name:
            continue
        entries.append((name, "https://a.111477.xyz" + url))
    if not entries:
        raise RuntimeError("index_parse_empty")

    with sqlite3.connect(db) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS movies(
                       id INTEGER PRIMARY KEY, title TEXT UNIQUE NOT NULL,
                       page_url TEXT NOT NULL, fetched_at INTEGER)""")
        before = c.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
        c.executemany(
            "INSERT INTO movies(title,page_url) VALUES(?,?) "
            "ON CONFLICT(title) DO UPDATE SET page_url=excluded.page_url",
            entries)
        after = c.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
    out = {"fetched_entries": len(entries), "before": before, "after": after,
           "seconds": round(time.time() - t0, 1)}
    if verbose:
        print(f"index: {len(entries)} entries in {out['seconds']}s "
              f"(db {before} -> {after} movies)")
    return out


def stats(db: Path = DB) -> dict:
    with sqlite3.connect(db) as c:
        total = c.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
        with_files = c.execute(
            "SELECT COUNT(DISTINCT movie_id) FROM files").fetchone()[0] \
            if c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='files'").fetchone()[0] else 0
        years = c.execute(
            "SELECT COUNT(*) FROM movies WHERE title GLOB '*(20[0-9][0-9])*'").fetchone()[0]
    return {"movies": total, "with_releases": with_files, "with_year": years}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()
    if a.stats:
        print(stats())
        return
    refresh()
    print(stats())


if __name__ == "__main__":
    main()
