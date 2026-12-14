#!/usr/bin/env python3
"""
plan_aggregator.py - fill queue.db from the 691544349.xyz aggregator.

That site fans one request out over 24 scrapers (111477, 4khdhub, lightdl, fzmovies,
multishows, uhdmovies, ...) and returns their direct links as NDJSON. It is the
cheapest way to cover many sites at once, because each film costs a single `/scrape`.

Cost per film is ~12 s with a warm Chrome (the challenge is solved once per session),
so this walks the catalogue serially - a second tab would not help, CDP is the bottleneck.

Links come back in groups: fzmovies returns the same file under three mirror hostnames,
so rows are deduplicated on (site, quality, size, filename).

    plan_aggregator.py --plan --limit 50
    plan_aggregator.py --plan --all --max-gb 4
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_691544349 as agg   # noqa: E402

DB = Path(__file__).resolve().parent.parent / "queue.db"
GB = 1024 ** 3


def db():
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def candidate_ids(limit: int | None, max_gb: float) -> list[dict]:
    """Catalogue films that still have no direct link of an acceptable size."""
    c = db()
    done = {r[0] for r in c.execute(
        "SELECT DISTINCT movie_id FROM releases WHERE state IN ('resolved','fetched')")}
    out = []
    for m in c.execute("SELECT id,title FROM movies WHERE title LIKE '%(20%' ORDER BY id DESC"):
        if m["id"] in done:
            continue
        out.append({"id": m["id"], "title": m["title"]})
    return out[:limit] if limit else out


def parse_size(text: str) -> int:
    if not text:
        return 0
    m = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB|GiB|MiB)", text, re.I)
    if not m:
        return 0
    v = float(m.group(1))
    return int(v * GB) if m.group(2).lower().startswith("g") else int(v * 1024 ** 2)


def tmdb_for(title: str) -> dict | None:
    """Match a catalogue title to a TMDB id, requiring the same year."""
    mm = re.match(r"^(.*?)\s*\((\d{4})\)", title)
    if not mm:
        return None
    name, year = mm.group(1), mm.group(2)
    for hit in agg.search(name):
        if hit["year"] == year and hit["kind"] == "movie":
            return hit
    return None


def qlabel(name: str, tags: list[str]) -> str:
    for t in tags or []:
        m = re.search(r"(2160p|1080p|720p|480p|4k)", str(t), re.I)
        if m:
            return m.group(1).lower().replace("4k", "2160p")
    m = re.search(r"(2160p|1080p|720p|480p)", name or "", re.I)
    return m.group(1).lower() if m else "unknown"


def work(film: dict, max_gb: float) -> list[dict]:
    hit = tmdb_for(film["title"])
    if not hit:
        return []
    rows = agg.resolve(hit["tmdb_id"], quality=None)
    seen, out = set(), []
    for r in rows:
        if r.get("delivery") != "direct":
            continue
        size = parse_size(r.get("size") or "")
        if max_gb and size > max_gb * GB:
            continue
        q = qlabel(r.get("name"), r.get("tags"))
        key = (r.get("site"), q, size, (r.get("name") or "")[:70])
        if key in seen:
            continue                       # fzmovies triplets, mirror hostnames
        seen.add(key)
        out.append({"movie_id": film["id"],
                    "file_title": (r.get("name") or r["url"])[:120],
                    "quality": q, "size_text": r.get("size") or "",
                    "size_bytes": size, "languages": "",
                    "hub_url": r["url"], "direct_url": r["url"],
                    "host": (r.get("site") or "agg").strip(),
                    "src_url": f"https://691544349.xyz/{'m'}/{hit['tmdb_id']}"})
    return out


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
                (r["movie_id"], r["file_title"], r["quality"], r["size_text"],
                 r["size_bytes"], r["languages"], r["hub_url"], r["direct_url"], r["host"],
                 now, r["src_url"]))
            n += 1
        except Exception:
            continue
    c.commit()
    c.close()
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--max-gb", type=float, default=6.0,
                    help="skip files larger than this (mass-download sanity cap)")
    a = ap.parse_args()
    if not a.plan:
        ap.print_help()
        return 1

    films = candidate_ids(None if a.all else a.limit, a.max_gb)
    print(f"films to try: {len(films)}", flush=True)
    t0 = time.time()
    hits = saved = 0
    for i, f in enumerate(films, 1):
        try:
            rows = work(f, a.max_gb)
        except Exception as e:
            print(f"  [{i}/{len(films)}] {f['title'][:40]} ERR {str(e)[:50]}", flush=True)
            continue
        if rows:
            hits += 1
            saved += save(rows)
        if i % 10 == 0 or rows:
            print(f"  [{i}/{len(films)}] {f['title'][:38]:40s} {len(rows)} links "
                  f"({hits} films / {saved} rows, {time.time() - t0:.0f}s)", flush=True)
    print(json.dumps({"tried": len(films), "films_with_links": hits, "saved": saved,
                      "yield_pct": round(100 * hits / max(len(films), 1), 1),
                      "seconds": round(time.time() - t0, 1)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
