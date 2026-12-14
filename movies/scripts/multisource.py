#!/usr/bin/env python3
"""
multisource.py - one headless resolver across every proven source.

Fourteen sites were proven to serve real film bytes over plain HTTP with no browser.
Most of them are skins over four stacks (hubcloud, vcloud, gdflix, the `_lp_*` gate),
so they all reduce to "find the film page, hand the host link to the existing module".

This module is the adapter layer: it gives every source the same two calls

    search(title)            -> [{"title", "url"}]
    resolve(url)             -> {"direct_url", "size", "quality", "host", "source"}

and adds a matcher that refuses wrong-year hits. Nothing here launches a browser.

    multisource.py --film "Thunderbolts (2025)"
    multisource.py --plan --limit 200 --sources vegamovies,fibwatch,movies4u
    multisource.py --list

Source notes, all measured:

    vegamovies   vegamoviez.cv (the registry entry is a decoy that redirects here);
                 14,278 releases; Typesense search via /ts-search.php
    rogmovies    nexdrive -> vcloud
    bollyflix    dl.fastdlserver.site 302 -> gdflix
    dudefilms    dflinks.cc archive -> hubcloud
    moviesdrive  /wp-json search -> mdrive archive -> hubcloud
    moviesmod    sitemap only (REST is Cloudflare-gated) -> _lp_* gate
    hdhub4u      Typesense proxy (search.pingora.fyi) -> hubcloud
    mlsbd        /wp-json -> savelinks.me -> gdflix
    zinkmovies   new3.zinkmovies.casa -> /file-dl/ -> hubcloud
    skymovies    search.php -> howblogs board -> gdflix first (hubcloud often expired)
    toonstream   JSON search; one-POST ad-gate bypass -> filesforever -> workers.dev
    movies4u     movies4u.one -> nexdrive -> fast-dl -> google
    fibwatch     BunnyCDN mp4/mkv, Range-honouring (the only resumable source)
    multishows   sitemap slugs -> gdlink/gdflix or hubcloud.one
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
DB = Path(__file__).resolve().parent.parent / "queue.db"


# ---------------------------------------------------------------- normalisation

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = re.sub(r"&#?\w+;", " ", s)
    s = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _first(d: dict, keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, "", 0):
            return v
    return None


def normalise_result(raw, source: str) -> dict | None:
    """Every module returns a slightly different dict; flatten it to one shape."""
    if not isinstance(raw, dict) or raw.get("error"):
        return None
    url = _first(raw, ("direct_url", "url", "direct", "file_url", "link"))
    if not url or not isinstance(url, str) or not url.startswith("http"):
        return None
    size = _first(raw, ("size", "size_bytes", "total", "content_length")) or 0
    try:
        size = int(size)
    except (TypeError, ValueError):
        size = 0
    q = _first(raw, ("quality", "res", "label")) or ""
    m = re.search(r"(2160p|1080p|720p|480p|4k)", str(q) or "", re.I)
    return {"direct_url": url, "size": size,
            "quality": (m.group(1).lower().replace("4k", "2160p") if m else ""),
            "host": raw.get("host") or source, "source": source,
            "filename": raw.get("filename") or ""}


SIZE_TXT = re.compile(r"(\d+(?:\.\d+)?)\s*(GB|GiB|MB|MiB)", re.I)
QUAL_TXT = re.compile(r"\b(2160p|1080p|720p|480p|4k)\b", re.I)


def infer(text: str) -> tuple[str, int]:
    """Quality and size usually live in the release title, not the resolver's return."""
    q = ""
    m = QUAL_TXT.search(text or "")
    if m:
        q = m.group(1).lower().replace("4k", "2160p")
    size = 0
    sm = SIZE_TXT.search(text or "")
    if sm:
        v = float(sm.group(1))
        size = int(v * (1024 ** 3 if sm.group(2).lower().startswith("g") else 1024 ** 2))
    return q, size


def good_match(want_title: str, want_year: str | None, cand_title: str) -> bool:
    """Name overlap plus a hard year check when both sides carry a year."""
    a, b = norm(want_title), norm(cand_title)
    if not a or not b:
        return False
    at = set(a.split())
    bt = set(b.split())
    if want_year:
        m = re.search(r"\b(19|20)\d{2}\b", b)
        if m:
            if m.group(0) != str(want_year):
                return False          # explicit wrong year: reject outright
        elif a != b:
            # no year to check, so only accept an exact title. Without this a
            # title like "Zodiac" matches "This Is the Zodiac Speaking".
            return False
    cover = len(at & bt) / max(len(at), 1)
    return cover >= 0.6 and (a in b or b in a or cover >= 0.75)


# ---------------------------------------------------------------- source adapters
# Each returns (results, err). A source that raises is reported, never fatal.

def _mod(name: str):
    return __import__(name)


def s_vegamovies(title, url=None, quality=None):
    m = _mod("site_vegamovies")
    if url:
        return m.resolve(url, quality=quality)
    return m.search(title)


def s_rogmovies(title, url=None, quality=None):
    m = _mod("site_rogmovies")
    return m.resolve(url) if url else m.search(title)


def s_bollyflix(title, url=None, quality=None):
    m = _mod("site_bollyflix")
    return m.resolve(url) if url else m.search(title)


def s_dudefilms(title, url=None, quality=None):
    m = _mod("site_dudefilms")
    return m.resolve(url) if url else m.search(title)


def s_moviesdrive(title, url=None, quality=None):
    m = _mod("site_moviesdrive")
    return m.resolve(url) if url else m.search(title)


def s_moviesmod(title, url=None, quality=None):
    m = _mod("site_moviesmod")
    return m.resolve(url) if url else m.search(title)


def s_hdhub4u(title, url=None, quality=None):
    m = _mod("site_hdhub4u")
    return m.resolve(url) if url else m.search(title)


def s_mlsbd(title, url=None, quality=None):
    m = _mod("site_mlsbd")
    return m.resolve(url) if url else m.search(title)


def s_zinkmovies(title, url=None, quality=None):
    m = _mod("site_zinkmovies")
    return m.resolve(url) if url else m.search(title)


def s_skymovies(title, url=None, quality=None):
    m = _mod("site_skymovies")
    return m.resolve(url) if url else m.search(title)


def s_toonstream(title, url=None, quality=None):
    m = _mod("site_toonstream")
    if url:
        return m.resolve_filesforever(url)
    return m.search(title)


def s_movies4u(title, url=None, quality=None):
    m = _mod("site_movies4u")
    return m.resolve(url) if url else m.search(title)


def s_fibwatch(title, url=None, quality=None):
    m = _mod("site_fibwatch")
    return m.resolve(url) if url else m.search(title)


def s_hindmoviez(title, url=None, quality=None):
    m = _mod("site_hindmoviez")
    return m.resolve(url) if url else m.search(title)


def s_rtally(title, url=None, quality=None):
    m = _mod("site_rtally")
    return m.resolve(url) if url else m.search(title)


def s_multishows(title, url=None, quality=None):
    m = _mod("multishows")
    if not url:
        return m.search(title)
    d = m.page_links(url)
    out = []
    for link in (d.get("links") or [])[:3]:
        try:
            out.append(m.resolve(link))
        except Exception:
            continue
    return out


SOURCES = {
    "vegamovies": s_vegamovies, "rogmovies": s_rogmovies, "bollyflix": s_bollyflix,
    "dudefilms": s_dudefilms, "moviesdrive": s_moviesdrive, "moviesmod": s_moviesmod,
    "hdhub4u": s_hdhub4u, "mlsbd": s_mlsbd, "zinkmovies": s_zinkmovies,
    "skymovies": s_skymovies, "toonstream": s_toonstream, "movies4u": s_movies4u,
    "fibwatch": s_fibwatch, "multishows": s_multishows,
    "hindmoviez": s_hindmoviez, "rtally": s_rtally,
}


def _as_list(x) -> list:
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        return [x]
    return []


def finalise(url: str, session=None) -> str | None:
    """A nested option points at a *host page*, not a file; walk the last hop(s)."""
    try:
        if "pixel.hubcloud" in url or "hubcloud" in url and "?id=" in url:
            # One GET: it 302s to .../dl.php?link=<final google url>. The link param is
            # the file, so there is nothing to decrypt - this is the easy path.
            from curl_cffi import requests as _http
            import re as _re
            ss = _http.Session(impersonate="chrome")
            rr = ss.get(url, timeout=40, allow_redirects=True)
            m = _re.search(r"[?&]link=([^&\s\"']+)", str(rr.url) + " " + rr.text[:4000])
            if m:
                from urllib.parse import unquote
                cand = unquote(m.group(1))
                if cand.startswith("http"):
                    return cand
        if "?id=" in url:
            # pixel.hubcloud.mov/?id=<blob> is the same cipher greenmotors uses: decode it
            # first, then the plain hubcloud drive resolver takes over.
            import gmdecrypt, hubcloud
            blob = url.split("?id=", 1)[1]
            drive = gmdecrypt.decode(blob)
            if not drive or "http" not in str(drive):
                return None
            r = hubcloud.resolve(str(drive))
            return (r or {}).get("direct_url") if isinstance(r, dict) else getattr(r, "direct_url", None)
        if "greenmotors.club" in url or "hubcloud" in url or "pixel.hubcloud" in url:
            import hubcloud
            r = hubcloud.resolve(url)
            return (r or {}).get("direct_url") if isinstance(r, dict) else None
        if "gdflix" in url:
            import gdflix
            r = gdflix.resolve(url)
            return (r or {}).get("direct_url") if isinstance(r, dict) else None
        if "vcloud" in url:
            import vcloud
            r = vcloud.resolve(url)
            return r.as_dict().get("direct_url") if hasattr(r, "as_dict") else None
    except Exception:
        return None
    return None


def unwrap_rich(raw, source: str, go_final: bool = False) -> list[dict]:
    """Sources like hdhub4u return {options:[{label,size_bytes,links:[{url}],best}]}.

    Flattening that is the difference between "site has 3,245 of our films" and
    "site contributed 0 links" - the collector simply didn't recognise the shape.
    """
    if not isinstance(raw, dict):
        return []
    opts = raw.get("options")
    if not isinstance(opts, list):
        return []
    out = []
    for o in opts:
        if not isinstance(o, dict):
            continue
        label = str(o.get("label") or "")
        cands = []
        best = o.get("best") or {}
        if isinstance(best, dict) and best.get("url"):
            cands.append(best["url"])
        for l in (o.get("links") or []):
            if isinstance(l, dict) and l.get("url"):
                cands.append(l["url"])
        for u in cands[:1]:
            direct = finalise(u) if go_final else u
            if not direct:
                continue
            q, sz = infer(label)
            out.append({"direct_url": direct, "size": int(o.get("size_bytes") or sz or 0),
                        "quality": q, "host": source, "source": source,
                        "page": raw.get("page") or "", "filename": ""})
    return out


def try_source(name: str, title: str, year: str | None, quality: str | None,
               resolve_top: int = 1) -> list[dict]:
    """Search one source, match, resolve. Returns normalised links."""
    fn = SOURCES[name]
    try:
        hits = _as_list(fn(title))
    except Exception as e:
        return [{"source": name, "error": f"search:{type(e).__name__}:{str(e)[:70]}"}]
    pages = [h for h in hits if isinstance(h, dict) and h.get("url")
             and good_match(title, year, h.get("title") or "")]
    if not pages:
        return []
    out = []
    for page in pages[:resolve_top]:
        try:
            raw = fn(title, url=page["url"], quality=quality)
        except Exception as e:
            out.append({"source": name, "error": f"resolve:{type(e).__name__}:{str(e)[:70]}"})
            continue
        rich = unwrap_rich(raw, name)
        if rich:
            for r in rich:
                r["page"] = page["url"]; r["matched_title"] = page.get("title")
            out.extend(rich)
            continue
        for item in _as_list(raw):
            r = normalise_result(item, name)
            if r:
                r["page"] = page["url"]
                r["matched_title"] = page.get("title")
                blob = " ".join(str(x) for x in (page.get("title"), r.get("filename"),
                                                 page["url"], r.get("quality")))
                q2, s2 = infer(blob)
                r["quality"] = r.get("quality") or q2
                r["size"] = r.get("size") or s2
                out.append(r)
    return out


def research(title: str, year: str | None = None, sources=None,
             quality: str | None = None, workers: int = 8) -> dict:
    names = sources or list(SOURCES)
    found, errors = [], {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(try_source, n, title, year, quality): n for n in names}
        for f in as_completed(futs):
            for r in f.result() or []:
                if "error" in r:
                    errors.setdefault(r["source"], r["error"])
                else:
                    found.append(r)
    uniq, seen = [], set()
    for r in found:
        if r["direct_url"] in seen:
            continue
        seen.add(r["direct_url"])
        uniq.append(r)
    return {"title": title, "year": year, "links": uniq, "errors": errors,
            "sources_hit": sorted({r["source"] for r in uniq})}


# ---------------------------------------------------------------- persistence

def save(rows: list[dict], movie_id: int, src_page: str) -> int:
    if not rows:
        return 0
    c = sqlite3.connect(DB, timeout=90)
    c.execute("PRAGMA journal_mode=WAL")
    now = int(time.time())
    n = 0
    for r in rows:
        try:
            c.execute(
                "INSERT INTO releases(movie_id,file_title,quality,size_text,size_bytes,languages,"
                "hub_url,direct_url,host,state,updated_at,src_url) VALUES(?,?,?,?,?,?,?,?,?,'resolved',?,?) "
                "ON CONFLICT(movie_id,file_title) DO UPDATE SET direct_url=excluded.direct_url, "
                "host=excluded.host, state='resolved', updated_at=excluded.updated_at",
                (movie_id, (r.get("filename") or r["direct_url"])[:120],
                 r.get("quality") or "unknown",
                 f"{r['size'] / 2**30:.2f} GiB" if r.get("size") else "",
                 r.get("size") or 0, "", r.get("page") or r["direct_url"],
                 r["direct_url"], r.get("source") or "unknown",
                 now, src_page))
            n += 1
        except Exception:
            continue
    c.commit()
    c.close()
    return n


def unknowns(limit: int | None) -> list[dict]:
    c = sqlite3.connect(DB, timeout=60)
    done = {r[0] for r in c.execute(
        "SELECT DISTINCT movie_id FROM releases WHERE state IN ('resolved','fetched')")}
    rows = []
    for mid, title in c.execute("SELECT id,title FROM movies WHERE title LIKE '%(20%' "
                                "ORDER BY id DESC"):
        if mid in done:
            continue
        rows.append({"id": mid, "title": title})
    c.close()
    return rows[:limit] if limit else rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--film")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--sources", help="comma separated subset")
    ap.add_argument("--quality")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    srcs = a.sources.split(",") if a.sources else None

    if a.list:
        for n in SOURCES:
            print(" ", n)
        return 0

    if a.film:
        m = re.match(r"^(.*?)\s*\((\d{4})\)", a.film)
        title, year = (m.group(1), m.group(2)) if m else (a.film, None)
        res = research(title, year, srcs, a.quality, a.workers)
        print(f"{a.film}: {len(res['links'])} links from {res['sources_hit']}")
        for r in sorted(res["links"], key=lambda x: x.get("size") or 0):
            print(f"  {r['source']:12s} {r.get('quality') or '-':>7} "
                  f"{r['size'] / 2**30:6.2f} GiB  {r['direct_url'][:78]}")
        for s, e in res["errors"].items():
            print(f"  ! {s}: {e}")
        return 0

    if a.plan:
        films = unknowns(a.limit)
        print(f"films to try: {len(films)} across {len(srcs or SOURCES)} sources", flush=True)
        t0 = time.time()
        hit = saved = 0
        for i, f in enumerate(films, 1):
            m = re.match(r"^(.*?)\s*\((\d{4})\)", f["title"])
            if not m:
                continue
            try:
                res = research(m.group(1), m.group(2), srcs, a.quality, a.workers)
            except Exception as e:
                print(f"  [{i}] {f['title'][:40]} ERR {str(e)[:40]}", flush=True)
                continue
            if res["links"]:
                hit += 1
                saved += save(res["links"], f["id"],
                              res["links"][0].get("page") or "")
            if i % 10 == 0 or res["links"]:
                print(f"  [{i}/{len(films)}] {f['title'][:36]:38s} "
                      f"{len(res['links']):2d} links {res['sources_hit']} "
                      f"({hit} films, {saved} rows, {time.time() - t0:.0f}s)", flush=True)
        print(json.dumps({"tried": len(films), "films_with_links": hit, "saved": saved,
                          "seconds": round(time.time() - t0, 1)}, indent=1))
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
