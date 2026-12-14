#!/usr/bin/env python3
"""
plan_hblinks.py - fill queue.db with direct R2 links straight from the HUBLinks index.

The 4KHDHub path needs a catalogue page, a greenmotors decrypt and a hub fetch before
it knows a direct URL. The HUBLinks index skips all of that: an archive page carries a
plain `hubcloud.mov/drive/<id>` link, and hubcloud.py turns that into a pre-signed R2
URL in two GETs.

So for any film the index knows:

    hblinks row  ->  /archives/<id>  (1 GET, gives the hub link)
                 ->  hubcloud.resolve (2 GETs, gives the signed R2 URL)

It writes into the same `releases` table the rest of the pipeline uses, so the runner
workflow and fetch_direct.py need no changes.

    plan_hblinks.py --plan --limit 200 --quality 1080p
    plan_hblinks.py --stats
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
import hubcloud  # noqa: E402

DB = Path(__file__).resolve().parent.parent / "queue.db"
QUALITY_ORDER = {"2160p": 0, "1080p": 1, "720p": 2, "480p": 3}
TAG_RE = re.compile(r"<[^>]+>")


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


def ensure_index(max_age_days: int | None = 180) -> dict:
    """(name,year) -> [rows], best quality first.

    Freshness matters more than anything else here: hubcloud drive ids are expired
    server-side after a while, and in a 20-post random sample the old ones resolved
    0/18 while the newest resolved 14/14. So by default only recent posts are used.
    """
    c = db()
    sql = ("SELECT id,name,year,quality,tenbit,link,title,published FROM hblinks "
           "WHERE year IS NOT NULL AND quality IS NOT NULL")
    args: list = []
    if max_age_days:
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%S",
                               time.gmtime(time.time() - max_age_days * 86400))
        sql += " AND published >= ?"
        args.append(cutoff)
    rows = c.execute(sql + " ORDER BY id DESC", args).fetchall()
    idx: dict[tuple[str, int], list[dict]] = {}
    for r in rows:
        idx.setdefault((norm(r["name"]), r["year"]), []).append(dict(r))
    for v in idx.values():
        v.sort(key=lambda r: (QUALITY_ORDER.get(r["quality"], 9), -r["tenbit"]))
    return idx


def catalogue(skip_done: bool = True) -> list[dict]:
    c = db()
    done = set()
    if skip_done:
        done = {r[0] for r in c.execute(
            "SELECT DISTINCT movie_id FROM releases WHERE state IN ('resolved','fetched')")}
    return [dict(r) for r in c.execute("SELECT id,title,page_url FROM movies "
                                       "WHERE title LIKE '%(20%'") if r["id"] not in done]


def plan_one(movie: dict, idx: dict, want_quality: str | None) -> list[dict]:
    """Resolve up to two releases for one film (wanted quality, then the next best)."""
    m = re.match(r"^(.*?)\s*\((\d{4})\)", movie["title"])
    if not m:
        return []
    key = (norm(m.group(1)), int(m.group(2)))
    cands = idx.get(key)
    if not cands:
        return []
    if want_quality:
        pref = [c for c in cands if c["quality"] == want_quality]
        rest = [c for c in cands if c["quality"] != want_quality]
        cands = pref + rest

    out = []
    for c in cands[:2]:
        try:
            links = _archive_hub(c["link"])
        except Exception:
            continue
        for hub_url in links:
            try:
                res = hubcloud.resolve(hub_url)
            except Exception as e:
                if "expired" in str(e).lower():
                    continue          # dead drive id, try the next archive
                continue
            d = res.as_dict() if hasattr(res, "as_dict") else dict(res)
            direct = d.get("direct_url") or ""
            if "r2.cloudflarestorage.com" not in direct:
                continue
            out.append({
                "movie_id": movie["id"],
                "file_title": c["title"],
                "quality": c["quality"],
                "size_text": f"{d.get('size', 0) / 2**30:.2f} GiB",
                "size_bytes": d.get("size") or 0,
                "languages": "multi" if "Hindi" in (d.get("filename") or "") else "",
                "hub_url": hub_url,
                "direct_url": direct,
                "host": d.get("host") or "hubcloud",
                "src_url": c["link"],
            })
            break                      # one good link per archive is enough
    return out


def _archive_hub(archive_url: str) -> list[str]:
    from curl_cffi import requests as http
    r = http.get(archive_url, impersonate="chrome", timeout=40,
                 headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                                        "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"})
    if r.status_code != 200:
        return []
    hubs = re.findall(r"https://hubcloud\.[a-z]+/drive/[A-Za-z0-9]+", r.text)
    drives = re.findall(r"https://hubdrive\.[a-z]+/file/\d+", r.text)
    return list(dict.fromkeys(hubs + drives))


def save(rows: list[dict]) -> int:
    if not rows:
        return 0
    now = int(time.time())
    c = db()
    n = 0
    for r in rows:
        try:
            c.execute(
                "INSERT INTO releases(movie_id,file_title,quality,size_text,size_bytes,languages,"
                "hub_url,direct_url,host,state,updated_at,src_url) "
                "VALUES(?,?,?,?,?,?,?,?,?,'resolved',?,?) "
                "ON CONFLICT(movie_id,file_title) DO UPDATE SET direct_url=excluded.direct_url, "
                "size_bytes=excluded.size_bytes, hub_url=excluded.hub_url, state='resolved', "
                "updated_at=excluded.updated_at, src_url=excluded.src_url",
                (r["movie_id"], r["file_title"], r["quality"], r["size_text"], r["size_bytes"],
                 r["languages"], r["hub_url"], r["direct_url"], r["host"], now, r["src_url"]))
            n += 1
        except Exception:
            continue
    c.commit()
    return n


def stats() -> dict:
    c = db()
    with_link = c.execute("SELECT COUNT(*) FROM releases WHERE state='resolved' "
                          "AND direct_url LIKE '%r2.cloudflarestorage%'").fetchone()[0]
    movies = c.execute("SELECT COUNT(DISTINCT movie_id) FROM releases "
                       "WHERE state='resolved'").fetchone()[0]
    gb = c.execute("SELECT COALESCE(SUM(size_bytes),0)/1073741824.0 FROM releases "
                   "WHERE state='resolved'").fetchone()[0]
    return {"resolved_links": with_link, "movies": movies, "total_gib": round(gb, 1)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--limit", type=int, default=200, help="how many films to attempt")
    ap.add_argument("--quality", default=None, help="prefer 1080p/720p/2160p")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--all", action="store_true", help="do not skip films already resolved")
    ap.add_argument("--max-age-days", type=int, default=180,
                    help="only use index posts newer than this (0 = no limit)")
    a = ap.parse_args()

    if a.stats:
        print(json.dumps(stats(), indent=1))
        return 0
    if not a.plan:
        ap.print_help()
        return 1

    idx = ensure_index(a.max_age_days or None)
    films = catalogue(skip_done=not a.all)
    matched = []
    for m in films:
        mm = re.match(r"^(.*?)\s*\((\d{4})\)", m["title"])
        if mm and (norm(mm.group(1)), int(mm.group(2))) in idx:
            matched.append(m)
    print(f"index keys: {len(idx)} | unresolved films: {len(films)} | "
          f"films the index knows: {len(matched)}")
    films = matched

    t0 = time.time()
    found = saved = attempted = 0
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(plan_one, m, idx, a.quality): m for m in films[:a.limit]}
        for f in as_completed(futs):
            attempted += 1
            rows = f.result() or []
            if rows:
                found += 1
                saved += save(rows)
            if attempted % 25 == 0:
                print(f"  {attempted} films, {found} with links, {saved} releases, "
                      f"{time.time() - t0:.0f}s", flush=True)
    print(json.dumps({"attempted": attempted, "films_with_links": found,
                      "releases_saved": saved, "seconds": round(time.time() - t0, 1)}, indent=1))
    print(json.dumps(stats(), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
