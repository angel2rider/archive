#!/usr/bin/env python3
"""Resolve straight from the crawled index - no search step at all.

Per-film searching was the bottleneck: it costs a live request chain per title and its
hit rate depends on each site's search working. src_catalogue already holds the page URL
for ~12k catalogue films, so the expensive part can be skipped: hand the known URL to the
source's resolve() and keep whatever bytes come back.

    plan_indexed.py --limit 50 --dry-run     # show what would be resolved
    plan_indexed.py --limit 50               # resolve and store into `releases`
"""
from __future__ import annotations
import argparse, json, random, re, sqlite3, sys, time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coverage as cov            # name_year + noise stripping
import multisource as ms

DB = Path(__file__).resolve().parent.parent / "queue.db"

# source -> adapter key in multisource.SOURCES; only sources whose resolve() takes the
# film page URL we crawled (i.e. not the query-driven ones).
PAGE_SOURCES = {"vegamoviez": "vegamovies", "hblinks": "hblinks", "movies4u": "movies4u",
                "rogmovies": "rogmovies", "bollyflix": "bollyflix", "dudefilms": "dudefilms",
                "moviesdrive": "moviesdrive", "moviesmod": "moviesmod", "hdhub4u": "hdhub4u",
                "mlsbd": "mlsbd", "skymovies": "skymovies", "hindmoviez": "hindmoviez",
                "rtally": "rtally", "lightdl": "lightdl", "ms_movies": "multishows"}


def build_index():
    """(name, year) -> [(source, url)] for every catalogue row we crawled."""
    c = sqlite3.connect(DB)
    idx = defaultdict(list)
    for s, t, y, u in c.execute("SELECT source,title,year,url FROM src_catalogue"):
        nm, yr = cov.name_year(t or "")
        if nm and (yr or y):
            idx[(nm, yr or y)].append((s, u))
    for t, cols, label in (("hblinks", "title,year,link", "hblinks"),
                           ("lightdl", "film,year,url", "lightdl"),
                           ("ms_movies", "title,year,url", "ms_movies")):
        for ttl, yr, u in c.execute(f"SELECT {cols} FROM {t}"):
            nm = cov.norm(ttl or "")
            if nm and yr:
                idx[(nm, int(yr))].append((label, u))
    c.close()
    return idx


def candidates(mid, title, idx, max_per_film=3):
    nm, yr = cov.name_year(title)
    rows = idx.get((nm, yr))
    if not rows:
        return []
    # prefer sources we know how to resolve from a page URL, and spread across sources
    seen, out = set(), []
    for s, u in rows:
        if s not in PAGE_SOURCES or s in seen:
            continue
        seen.add(s)
        out.append((s, u))
    return out[:max_per_film]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sample", action="store_true", help="random sample instead of newest")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--workers", type=int, default=10)
    a = ap.parse_args()

    idx = build_index()
    c = sqlite3.connect(DB)
    have = {r[0] for r in c.execute("SELECT DISTINCT movie_id FROM releases WHERE state='resolved'")}
    films = [(m, t) for m, t in c.execute("SELECT id,title FROM movies") if m not in have]
    c.close()
    # deterministic order: matchable films first, then newest-first
    ready = []
    for mid, title in films:
        cands = candidates(mid, title, idx)
        if cands:
            ready.append((mid, title, cands))
    ready.sort(key=lambda x: -x[0])
    if a.sample:
        random.seed(a.seed); ready = random.sample(ready, min(a.limit, len(ready)))
    else:
        ready = ready[:a.limit]

    print(f"index has page URLs for {len(ready)} films in this batch", flush=True)
    if a.dry_run:
        for mid, title, cands in ready[:15]:
            print(f"  {title[:40]:42s} {[s for s, _ in cands]}")
        return 0

    def one(item):
        mid, title, cands = item
        links = []
        for s, u in cands:
            adapter = ms.SOURCES.get(PAGE_SOURCES[s])
            if not adapter:
                continue
            try:
                raw = adapter(title, url=u)
            except Exception:
                continue
            for item in ms._as_list(raw):
                r = ms.normalise_result(item, s)
                if r:
                    q, sz = ms.infer(f"{title} {u}")
                    r["quality"] = r.get("quality") or q
                    r["size"] = r.get("size") or sz
                    r["page"] = u
                    links.append(r)
            if links:
                break              # first source that yields bytes wins
        return mid, title, links

    hit = rows = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for i, (mid, title, links) in enumerate(ex.map(one, ready), 1):
            if links:
                hit += 1
                rows += ms.save(links, mid, links[0].get("page") or "")
                print(f"  [{i}] {title[:36]:38s} {len(links)} links {links[0]['source']} "
                      f"({time.time()-t0:.0f}s)", flush=True)
            elif i % 25 == 0:
                print(f"  [{i}/{len(ready)}] {hit} films, {time.time()-t0:.0f}s", flush=True)
    print(json.dumps({"tried": len(ready), "films_with_links": hit, "rows": rows,
                      "rate": round(100 * hit / max(1, len(ready)), 1),
                      "seconds": round(time.time() - t0)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
