#!/usr/bin/env python3
"""
catalog.py - treat a.111477.xyz as a *catalogue*, not a download source.

It knows 21k+ movie folders and, per folder, every release with its size. That is
exactly what you need to decide "what should I get and at what quality" -- the
bytes can then come from wherever is cheapest to fetch (torrents, debrid, mirrors).

Three layers, each usable on its own:

    index      crawl /movies/            -> titles(id, name, year, page_url)
    releases   crawl one folder          -> releases(movie_id, name, size, url, parsed...)
    want       select across the catalog -> wanted rows for a downloader

Everything lands in SQLite (`CATALOG_DB`, default catalog.db) so the 21k-folder
crawl is a one-off, resumable job rather than something you repeat per run.

    python3 catalog.py index                  # ~21.7k folders, resumable
    python3 catalog.py index --limit 200      # quick look
    python3 catalog.py releases "Thunderbolts"
    python3 catalog.py want --min-quality 1080p --max-gb 8 -o wanted.json
    python3 catalog.py stats
"""

from __future__ import annotations

import argparse
import html as _html
import json
import os
import pathlib
import re
import sqlite3
import sys
import time
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cfclear  # noqa: E402

BASE = "https://a.111477.xyz"
DB_PATH = pathlib.Path(os.environ.get("CATALOG_DB") or (HERE / "catalog.db"))

# the folders are plain Apache autoindex tables with data-* attributes
ROW_RE = re.compile(
    r'<tr[^>]*data-entry="true"[^>]*data-name="(?P<name>[^"]*)"[^>]*data-url="(?P<url>[^"]*)"'
    r'.*?<td class="size"[^>]*data-sort="(?P<size>\d+)"',
    re.S,
)

QUALITY_RANK = {"480p": 1, "576p": 2, "720p": 3, "1080p": 4, "1440p": 5, "2160p": 6}

# --------------------------------------------------------------------------- #
# release-name parsing
# --------------------------------------------------------------------------- #
TOKENS = {
    "resolution": r"\b(2160p|1440p|1080p|720p|576p|480p|4k)\b",
    # source is tested in priority order: a name can carry both WEB-DL and VOSTFR
    "source": [r"\b(REMUX)\b", r"\b(BluRay|BDRip|BRRip)\b", r"\b(WEB-?DL)\b",
               r"\b(WEB-?Rip)\b", r"\b(WEB)\b", r"\b(HDTV)\b", r"\b(DVDRip|HDRip)\b",
               r"\b(DVDSCR)\b", r"\b(CAM|TS|TC)\b"],
    "codec": r"\b(x\.?265|h\.?265|hevc|x\.?264|h\.?264|av1|xvid|divx|mpeg-?2|vp9)\b",
    "lang": r"\b(VOSTFR|TRUEFRENCH|SUBFRENCH|MULTI|FRENCH|LATINO|VF)\b",
    "audio": r"\b(DDP|DD\+|DD|EAC3|AC3|DTS-?HD|DTS-?X|DTS|TrueHD|Atmos|AAC|FLAC|OPUS|MP3)[ .]?(\d[.\d]*)?",
}


def parse_release(name: str) -> dict:
    """Structured view of e.g. Thunderbolts.2025.1080p.BluRay.AV1.DDP.5.1-dAV1nci.mkv"""
    stem = re.sub(r"\.(mkv|mp4|avi|m4v)$", "", name, flags=re.I)
    out: dict = {"name": name, "stem": stem}

    m = re.search(r"\b(19\d{2}|20\d{2})\b", stem)
    out["year"] = int(m.group(1)) if m else None
    head = stem[: m.start()] if m else stem
    head = re.split(TOKENS["resolution"], head, flags=re.I)[0]
    out["title"] = re.sub(r"[._]+", " ", head).strip(" -") or None

    for key, pattern in TOKENS.items():
        if key == "source":
            mm = None
            for pat in pattern:
                mm = re.search(pat, stem, re.I)
                if mm:
                    break
        else:
            mm = re.search(pattern, stem, re.I)
        if not mm:
            out[key] = None
            continue
        val = mm.group(1).lower()
        if key == "resolution":
            val = "2160p" if val in ("4k", "2160p") else val
        out[key] = re.sub(r"[.\s]+", "", val) if key == "audio" else val.replace(".", "")

    # audio channel suffix: DDP.5.1 -> 5.1
    if out.get("audio"):
        mm = re.search(r"\b(DDP|DD|EAC3|AC3|AAC|DTS)[. ]?(\d\.\d)\b", stem, re.I)
        out["audio"] = f"{mm.group(1).lower()}-{mm.group(2)}" if mm else out["audio"]

    out["group"] = stem.rsplit("-", 1)[1].strip() if "-" in stem else None
    out["quality_rank"] = QUALITY_RANK.get(out.get("resolution") or "", 0)
    return out


# --------------------------------------------------------------------------- #
# storage
# --------------------------------------------------------------------------- #
def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS titles (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            page_url TEXT NOT NULL,
            year INTEGER,
            crawled_at INTEGER,
            release_count INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS releases (
            id INTEGER PRIMARY KEY,
            movie_id INTEGER NOT NULL REFERENCES titles(id),
            name TEXT NOT NULL,
            size INTEGER,
            url TEXT,
            year INTEGER, resolution TEXT, source TEXT, codec TEXT,
            audio TEXT, grp TEXT, quality_rank INTEGER,
            UNIQUE(movie_id, name)
        );
        CREATE INDEX IF NOT EXISTS rel_movie ON releases(movie_id);
        CREATE INDEX IF NOT EXISTS rel_q ON releases(quality_rank);
        """
    )
    return con


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- #
# crawling
# --------------------------------------------------------------------------- #
def get(url, timeout=90, attempts=5):
    """Polite GET with 429 backoff (the site throttles aggressively)."""
    import cfclear as _c
    from curl_cffi import requests as http

    st = _c.load_cache() or _c.ensure_clearance(verbose=False, url=url)
    for i in range(attempts):
        try:
            r = http.get(url, impersonate="chrome", timeout=timeout,
                         headers={"User-Agent": _c.load_cache()["user_agent"] if _c.load_cache() else "Mozilla/5.0",
                                  "Accept": "text/html,*/*",
                                  "Cookie": _c.cookie_header(st)})
        except Exception as e:
            log(f"  [net] {type(e).__name__}: {e}")
            time.sleep(3 * (i + 1))
            continue
        if r.status_code == 200:
            return r
        if r.status_code in (429, 403):
            wait = float(r.headers.get("retry-after") or 15)
            log(f"  [{r.status_code}] cooling down {wait:.0f}s")
            time.sleep(wait + 2)
            st = _c.ensure_clearance(force=True, verbose=False)
            continue
        return r
    return r


def crawl_index(limit=0, refresh=False):
    con = db()
    if refresh:
        con.execute("DELETE FROM titles")
        con.commit()
    r = get(BASE + "/movies/")
    if r.status_code != 200:
        raise SystemExit(f"/movies/ index: HTTP {r.status_code}")
    rows = re.findall(r'<a href="([^"]+/)">', r.text)
    log(f"index lists {len(rows)} folders")
    added = 0
    for path in rows:
        rel = path.strip("/")
        if rel.startswith("movies/"):
            rel = rel[len("movies/"):]
        if not rel:
            continue
        name = _html.unescape(urllib.parse.unquote(rel.rstrip("/")))
        if limit and added >= limit:
            break
        try:
            con.execute(
                "INSERT OR IGNORE INTO titles(name, page_url, year) VALUES (?,?,?)",
                (name, f"{BASE}/movies/{rel.rstrip('/')}/", parse_release(name)["year"]),
            )
            added += con.total_changes and 1
        except sqlite3.Error as e:
            log(f"  [db] {name}: {e}")
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM titles").fetchone()[0]
    log(f"titles in catalog: {n}")
    return con


def crawl_releases(title_query, limit=0):
    """Fetch folder pages for titles matching `title_query` (substring or regex)."""
    con = db()
    rx = re.compile(title_query, re.I)
    todo = [r for r in con.execute("SELECT * FROM titles ORDER BY id") if rx.search(r["name"])]
    if limit:
        todo = todo[:limit]
    log(f"crawling {len(todo)} folder(s)")
    total = 0
    for row in todo:
        r = get(row["page_url"])
        if r.status_code != 200:
            log(f"  {row['name']}: HTTP {r.status_code}")
            continue
        got = 0
        for m in ROW_RE.finditer(r.text):
            fname = _html.unescape(m.group("name"))
            size = int(m.group("size"))
            p = parse_release(fname)
            con.execute(
                """INSERT OR IGNORE INTO releases
                   (movie_id,name,size,url,year,resolution,source,codec,audio,grp,quality_rank)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (row["id"], fname, size, BASE + "/movies/" + _html.unescape(m.group("url")),
                 p["year"], p["resolution"], p["source"], p["codec"], p["audio"], p["group"], p["quality_rank"]),
            )
            got += 1
        con.execute("UPDATE titles SET crawled_at=?, release_count=? WHERE id=?",
                    (int(time.time()), got, row["id"]))
        con.commit()
        total += got
        log(f"  {row['name']}: {got} release(s)")
    log(f"releases stored: {total}")
    return con


def parse_size(s):
    m = re.match(r"([\d.]+)\s*([KMGT]?)", s.strip(), re.I)
    if not m:
        return None
    val, unit = float(m.group(1)), (m.group(2) or "").upper()
    return int(val * {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}[unit])


# --------------------------------------------------------------------------- #
# selection
# --------------------------------------------------------------------------- #
def cmd_want(a):
    con = db()
    min_rank = QUALITY_RANK.get(a.min_quality, 0)
    rows = con.execute(
        """SELECT r.*, t.name AS title FROM releases r JOIN titles t ON t.id=r.movie_id
           WHERE r.quality_rank >= ?""",
        (min_rank,),
    ).fetchall()
    by_title: dict[str, list] = {}
    for r in rows:
        if a.max_gb and (r["size"] or 0) > a.max_gb * (1 << 30):
            continue
        if a.min_gb and (r["size"] or 0) < a.min_gb * (1 << 30):
            continue
        if a.codec and (r["codec"] or "") != a.codec.lower():
            continue
        by_title.setdefault(r["title"], []).append(dict(r))

    out = []
    for title, rels in by_title.items():
        rels.sort(key=lambda r: (r["quality_rank"], r["size"] or 0), reverse=(a.pick == "best"))
        if a.pick == "smallest":
            rels.sort(key=lambda r: (r["quality_rank"], r["size"] or 0))
        out.append({"title": title, "chosen": rels[0],
                    "alternatives": rels[1:4] if a.alternatives else []})
    out.sort(key=lambda x: x["title"])
    dest = a.output or "-"
    text = json.dumps(out, indent=2, default=str)
    if dest == "-":
        print(text[: a.head] if a.head else text)
    else:
        pathlib.Path(dest).write_text(text)
        log(f"wrote {len(out)} title(s) -> {dest}")
    return out


def cmd_index(a):
    con = crawl_index(limit=a.limit, refresh=a.refresh)
    if a.releases:
        crawl_releases(a.releases, limit=a.release_limit)


def cmd_releases(a):
    crawl_releases(a.query, limit=a.limit)


def cmd_stats(a):
    con = db()
    t = con.execute("SELECT COUNT(*) FROM titles").fetchone()[0]
    c = con.execute("SELECT COUNT(*) FROM titles WHERE crawled_at IS NOT NULL").fetchone()[0]
    r = con.execute("SELECT COUNT(*) FROM releases").fetchone()[0]
    sz = con.execute("SELECT SUM(size) FROM releases").fetchone()[0] or 0
    print(f"titles          : {t:,}  (release lists fetched: {c:,})")
    print(f"releases        : {r:,}  ({sz / 2**40:.1f} TiB if you took everything)")
    for row in con.execute("""SELECT COALESCE(resolution,'?') q, COUNT(*) n, SUM(size)/1073741824.0 gb
                              FROM releases GROUP BY q ORDER BY n DESC"""):
        print(f"  {row['q']:<8} {row['n']:>7,}  {row['gb'] or 0:>9.1f} GiB")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("index", help="crawl /movies/ into the catalog")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--releases", help="also fetch release lists for titles matching this regex")
    p.add_argument("--release-limit", type=int, default=0)
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("releases", help="fetch release lists for matching titles")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(func=cmd_releases)

    p = sub.add_parser("want", help="select releases across the catalog")
    p.add_argument("--min-quality", default="1080p", choices=list(QUALITY_RANK))
    p.add_argument("--min-gb", type=float, default=0)
    p.add_argument("--max-gb", type=float, default=0)
    p.add_argument("--codec")
    p.add_argument("--pick", choices=["best", "smallest"], default="best")
    p.add_argument("--alternatives", action="store_true")
    p.add_argument("-o", "--output")
    p.add_argument("--head", type=int, default=3000)
    p.set_defaults(func=cmd_want)

    p = sub.add_parser("stats", help="what is in the catalog")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("parse", help="show parsed fields for a release name (debug)")
    p.add_argument("names", nargs="+")
    p.set_defaults(func=lambda a: [print(json.dumps(parse_release(n), indent=2)) for n in a.names])

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
