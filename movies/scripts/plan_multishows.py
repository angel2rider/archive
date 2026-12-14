#!/usr/bin/env python3
"""
plan_multishows.py - add multishows.top as a second source in queue.db.

multishows.top publishes its catalogue in a sitemap (1,538 /movie/ slugs) and about a
fifth of those pages carry the download anchors inline: `gdlink.dev/file/<id>` (which
mints a direct Google URL through gdflix.py with an empty captcha token) and sometimes
`hubcloud.one/drive/<id>` (resolved by hubcloud.py).

Slugs are title-only, so a catalogue film is matched by normalised name. Pages that
hide their links behind the Livewire "download" interaction simply produce nothing -
they are skipped, never guessed.

    plan_multishows.py --plan --limit 200
    plan_multishows.py --probe            # report yield without writing
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gdflix       # noqa: E402
import hubcloud     # noqa: E402
import multishows   # noqa: E402

DB = Path(__file__).resolve().parent.parent / "queue.db"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = re.sub(r"&#?\w+;", " ", s)
    s = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def db():
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def matches(limit: int | None = None) -> list[dict]:
    c = db()
    ms = {}
    for r in c.execute("SELECT slug,url FROM ms_movies"):
        ms[norm(r["slug"].replace("-", " "))] = r["url"]
    done = {r[0] for r in c.execute(
        "SELECT DISTINCT movie_id FROM releases WHERE state IN ('resolved','fetched')")}
    out = []
    for m in c.execute("SELECT id,title FROM movies WHERE title LIKE '%(20%'"):
        mm = re.match(r"^(.*?)\s*\((\d{4})\)", m["title"])
        if not mm or m["id"] in done:
            continue
        url = ms.get(norm(mm.group(1)))
        if url:
            out.append({"id": m["id"], "title": m["title"], "url": url})
    return out[:limit] if limit else out


def work(film: dict) -> list[dict]:
    s = multishows._session()
    try:
        page = multishows.page_links(film["url"], s)
    except Exception:
        return []
    rows = []
    for link in (page.get("links") or [])[:4]:
        try:
            res = multishows.resolve(link, s)
        except Exception:
            continue
        direct = res.get("direct_url") or ""
        if "googleusercontent" in direct:
            host, size, fname = "gdflix_google", 0, ""
        elif "r2.cloudflarestorage" in direct:
            host = "hubcloud_r2"
            size = res.get("size_bytes") or 0
            fname = res.get("filename") or ""
        else:
            continue
        rows.append({"movie_id": film["id"], "file_title": link.get("label") or link["url"],
                     "quality": link.get("quality") or "unknown",
                     "size_text": link.get("size_text") or "",
                     "size_bytes": size, "languages": "",
                     "hub_url": link["url"], "direct_url": direct, "host": host,
                     "src_url": film["url"]})
        if rows:
            break                     # one good link per film keeps this cheap
    return rows


def save(rows: list[dict]) -> int:
    if not rows:
        return 0
    c = db()
    now = int(time.time())
    n = 0
    for r in rows:
        try:
            c.execute(
                "INSERT INTO releases(movie_id,file_title,quality,size_text,size_bytes,languages,"
                "hub_url,direct_url,host,state,updated_at,src_url) "
                "VALUES(?,?,?,?,?,?,?,?,?,'resolved',?,?) "
                "ON CONFLICT(movie_id,file_title) DO UPDATE SET direct_url=excluded.direct_url, "
                "host=excluded.host, state='resolved', updated_at=excluded.updated_at",
                (r["movie_id"], r["file_title"][:120], r["quality"], r["size_text"],
                 r["size_bytes"], r["languages"], r["hub_url"], r["direct_url"], r["host"],
                 now, r["src_url"]))
            n += 1
        except Exception:
            continue
    c.commit()
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--limit", type=int, default=150)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()

    films = matches(a.limit)
    print(f"catalogue films with a multishows slug and no links yet: {len(films)}")
    if not (a.plan or a.probe):
        ap.print_help()
        return 1

    t0 = time.time()
    hits = saved = tried = 0
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(work, f): f for f in films}
        for f in as_completed(futs):
            tried += 1
            rows = f.result() or []
            if rows:
                hits += 1
                if a.plan:
                    saved += save(rows)
            if tried % 25 == 0:
                print(f"  {tried}/{len(films)} tried, {hits} with links, {saved} saved, "
                      f"{time.time() - t0:.0f}s", flush=True)
    print(json.dumps({"tried": tried, "films_with_links": hits, "saved": saved,
                      "yield_pct": round(100 * hits / max(tried, 1), 1),
                      "seconds": round(time.time() - t0, 1)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
