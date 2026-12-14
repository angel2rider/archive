#!/usr/bin/env python3
"""Index whole source catalogues once, so matching happens offline against queue.db.

Per-film searching costs a live request chain per title and caps out at a few percent of
the catalogue. Pulling a source's full catalogue once and JOINing it against our titles is
the cheap direction: one crawl, then unlimited matching.

Tables: src_catalogue(source, key, title, year, url) - key is the source's own id/slug.
"""
from __future__ import annotations
import argparse, html as _html, json, re, sqlite3, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, unquote, urljoin

from curl_cffi import requests as http

DB = Path(__file__).resolve().parent.parent / "queue.db"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/158.0.0.0 Safari/537.36")
TAG = re.compile(r"<[^>]+>")

CAP = 60_000          # rows per source
BUDGET = 900          # seconds per source
YEAR = re.compile(r"\b(19|20)\d{2}\b")


def sess():
    s = http.Session(impersonate="chrome"); s.headers.update({"User-Agent": UA}); return s


def db():
    c = sqlite3.connect(DB, timeout=90); c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS src_catalogue(
        source TEXT, key TEXT, title TEXT, year INTEGER, url TEXT,
        PRIMARY KEY(source, key))""")
    return c


def put(rows, prune=False):
    """Upsert rows. prune=True drops keys a full sweep no longer returns, so a re-run
    leaves the source exactly equal to its enumerator (and honours the cap)."""
    c = db(); now = int(time.time())
    for r in rows:
        c.execute("INSERT OR REPLACE INTO src_catalogue(source,key,title,year,url) "
                  "VALUES(?,?,?,?,?)",
                  (r["source"], r["key"], r["title"][:200], r.get("year"), r["url"]))
    if prune and rows:
        src = rows[0]["source"]
        kept = {r["key"] for r in rows}
        stale = [k for (k,) in c.execute(
            "SELECT key FROM src_catalogue WHERE source=?", (src,)) if k not in kept]
        c.executemany("DELETE FROM src_catalogue WHERE source=? AND key=?",
                      [(src, k) for k in stale])
        if stale:
            print(f"    pruned {len(stale)} stale keys for {src}", flush=True)
    c.commit(); c.close()
    return len(rows)


# ---- vegamoviez: REST ignores per_page AND page (every page returns the same 3 posts),
#                   so the sitemap is the only honest enumeration.
def vegamoviez(workers=8):
    s = sess()
    r = s.get("https://vegamoviez.cv/sitemap.xml", timeout=40)
    kids = re.findall(r"<loc>(.*?)</loc>", r.text)
    print(f"  vegamoviez: {len(kids)} sitemap children", flush=True)

    def fetch(u):
        for _ in range(3):
            try:
                rr = s.get(u, timeout=45)
                if rr.status_code == 200:
                    return re.findall(r"<loc>(.*?)</loc>", rr.text)
            except Exception:
                time.sleep(2)
        return []

    urls = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, part in enumerate(ex.map(fetch, kids), 1):
            urls.extend(part)
            if i % 10 == 0:
                print(f"    {i}/{len(kids)} children, {len(urls)} urls", flush=True)

    out, seen = [], set()
    for u in urls:
        slug = u.rstrip("/").rsplit("/", 1)[-1]
        if not slug or slug in seen:
            continue
        seen.add(slug)
        title = re.sub(r"[-_]+", " ", slug)
        m = re.search(r"\b(19|20)\d{2}\b", title)
        out.append({"source": "vegamoviez", "key": slug, "title": title,
                    "year": int(m.group(0)) if m else None, "url": u})
    return out


# ---- movies4u: its sitemap points at a dead domain but the slugs are still the shape
def movies4u():
    s = sess()
    r = s.get("https://movies4u.one/sitemap.xml", timeout=45)
    locs = re.findall(r"<loc>(.*?)</loc>", r.text)
    out = []
    for u in locs:
        slug = u.rstrip("/").rsplit("/", 1)[-1]
        if not slug or slug in ("bollywood-movies", "hollywood-movies"):
            continue
        title = slug.replace("-", " ")
        m = re.search(r"\b(19|20)\d{2}\b", title)
        out.append({"source": "movies4u", "key": slug, "title": title,
                    "year": int(m.group(0)) if m else None,
                    "url": f"https://movies4u.one/{slug}/"})
    return out


# ---- shared helpers for the whole-catalogue enumerators below
def clean(t: str) -> str:
    """Human-readable title: unescape entities, drop tags and the 'Download ' prefix."""
    t = _html.unescape(_html.unescape(t or ""))
    t = TAG.sub(" ", t)
    t = re.sub(r"^\s*(download|watch)\s+", "", t.strip(), flags=re.I)
    t = re.sub(r"\s*[-–—|]\s*$", "", t)
    return re.sub(r"\s+", " ", t).strip()


def slug_title(u: str) -> str:
    slug = u.rstrip("/").rsplit("/", 1)[-1]
    if slug.endswith(".html"):
        slug = slug[:-5]
    return clean(unquote(slug).replace("-", " ").replace("_", " "))


def year_of(title: str):
    """Release year, preferring a parenthesised one: '1917 (2019)' -> 2019, not 1917."""
    t = title or ""
    ceiling = time.gmtime().tm_year + 2
    m = re.search(r"\(\s*((?:19|20)\d{2})\s*\)", t)
    if m and 1900 <= int(m.group(1)) <= ceiling:
        return int(m.group(1))
    for m in YEAR.finditer(t):
        if 1900 <= int(m.group(0)) <= ceiling:
            return int(m.group(0))
    return None


def tidy_release(title: str):
    """Trim a release title at its year: 'Ae Dil Hai Mushkil (2016) Hindi ... [4.5GB]'
    -> 'Ae Dil Hai Mushkil (2016)'. Size/quality noise after the year is what defeats the
    name match in coverage.py, and the year is the only part a matcher needs."""
    t = clean(title)
    ceiling = time.gmtime().tm_year + 2            # a release year is never 2049
    m = re.search(r"\(\s*((?:19|20)\d{2})\s*\)", t)
    if m and 1900 <= int(m.group(1)) <= ceiling:
        t = t[:m.end()]
    else:
        for m in YEAR.finditer(t):
            if 1900 <= int(m.group(0)) <= ceiling:
                t = t[:m.end()]
                break
    return re.sub(r"[\s\-–—|,:/]+$", "", t).strip()


def row(source, key, title, url, year=None):
    t = tidy_release(title)
    return {"source": source, "key": str(key), "title": t,
            "year": year if year is not None else year_of(t),
            "url": url}


def fetch(s, url, tries=3, timeout=45, **kw):
    """GET with retries; returns the response or None. Never raises."""
    for i in range(tries):
        try:
            r = s.get(url, timeout=timeout, **kw)
            if r.status_code == 200:
                return r
            if r.status_code in (404, 410):
                return r
        except Exception:
            pass
        time.sleep(1 + i)
    return None


def wget(s, url, tries=3, timeout=45, **kw):
    r = fetch(s, url, tries, timeout, **kw)
    return r if r is not None and r.status_code == 200 else None


def locs(xml: str):
    return re.findall(r"<loc>\s*(.*?)\s*</loc>", xml or "")


# ---- WordPress REST: gives real post titles (with year), unlike slug-only sitemaps.
def wp_rest(source, base, workers=8, budget=BUDGET, cap=CAP):
    """Enumerate /wp-json/wp/v2/posts. Raises if `page` is ignored (the vegamoviez trap)."""
    t0 = time.time(); s = sess()
    url = f"{base}/wp-json/wp/v2/posts"
    args = {"per_page": 100, "_fields": "id,title,link"}

    def parse(r):
        try:
            return [(p["id"], clean(p["title"]["rendered"]), p["link"]) for p in r.json()]
        except Exception:
            return None

    r1 = wget(s, url, params={**args, "page": 1})
    if r1 is None:
        raise RuntimeError(f"{base} REST page1 not 200")
    p1 = parse(r1)
    if p1 is None:
        raise RuntimeError(f"{base} REST page1 not JSON: {r1.text[:120]!r}")
    try:
        pages = int(r1.headers.get("x-wp-totalpages") or 0)
    except ValueError:
        pages = 0
    if not pages:
        raise RuntimeError(f"{base} REST missing x-wp-totalpages")

    p2 = None
    if pages > 1:
        r2 = wget(s, url, params={**args, "page": 2})
        if r2 is None:
            raise RuntimeError(f"{base} REST page2 not 200")
        p2 = parse(r2)
        if p2 is None or [i for i, _, _ in p1] == [i for i, _, _ in p2]:
            raise RuntimeError(f"{base} REST ignores page= (page1==page2 ids)")
    print(f"  {source}: REST pages={pages}", flush=True)

    def grab(pg):
        if pg == 1:
            return p1
        if pg == 2 and p2 is not None:
            return p2
        rr = wget(s, url, params={**args, "page": pg})
        return (parse(rr) if rr is not None else None) or []

    pages = min(pages, (cap // 100) + 1)
    out, seen = [], set()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, part in enumerate(ex.map(grab, range(1, pages + 1)), 1):
            for pid, ttl, link in part:
                if pid in seen:
                    continue
                seen.add(pid)
                out.append(row(source, pid, ttl, link))
            if i % 25 == 0 or i == pages:
                print(f"    {i}/{pages} pages, {len(out)} posts, "
                      f"{round(time.time() - t0)}s", flush=True)
            if time.time() - t0 > budget:
                print(f"    budget hit at page {i}/{pages}", flush=True)
                break
    return out


def wp_sitemap(source, base, live=None, budget=BUDGET, cap=CAP, pattern=None):
    """WordPress sitemap index -> post sitemaps -> slugs. Used where REST is blocked."""
    t0 = time.time(); s = sess()
    index = None
    for path in ("/sitemap.xml", "/wp-sitemap.xml", "/sitemap_index.xml"):
        r = fetch(s, base + path)
        if r is not None and r.status_code == 200 and "<loc>" in r.text:
            index = r.text
            break
    if index is None:
        raise RuntimeError(f"{base} no sitemap at /sitemap.xml|/wp-sitemap.xml|/sitemap_index.xml")
    kids = locs(index)
    if "<sitemapindex" not in index:
        kids = [base + "/sitemap.xml"]
    print(f"  {source}: {len(kids)} sitemap children", flush=True)

    def grab(u):
        rr = wget(s, u)
        return locs(rr.text) if rr is not None else []

    urls = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for i, part in enumerate(ex.map(grab, kids), 1):
            urls.extend(part)
            if time.time() - t0 > budget:
                print(f"    budget hit after {i}/{len(kids)} children", flush=True)
                break
    out, seen = [], set()
    for u in urls[:cap]:
        if live:                        # sitemap points at a dead rotation domain
            u = re.sub(r"^https?://[^/]+", live, u)
        if re.search(r"/(category|tag|author|page|feed|search)/", u) or "?" in u:
            continue                    # taxonomy/pagination/query, not a release
        if u.endswith(".php"):
            continue
        if pattern and not re.search(pattern, u):
            continue
        slug = u.rstrip("/").rsplit("/", 1)[-1]
        stem = re.sub(r"\.html?$", "", slug)
        if re.fullmatch(r"(\d{3,4}p|4k|uhd|hdr|hq|sd|hd|\d+mb|\d+gb)", stem, re.I):
            continue                    # quality/size token, not a release
        if not stem or len(stem) < 4 or re.fullmatch(r"[\d.]+", stem) or slug in seen:
            continue
        seen.add(slug)
        out.append(row(source, slug, slug_title(u), u))
    return out


# ---- hdhub4u: keyless Typesense proxy. q=* does enumerate (found=14802).
def hdhub4u(budget=BUDGET, cap=CAP):
    s = sess()
    s.headers.update({"x-typesense-api-key": "xyz",
                      "Referer": "https://new18.hdhub4u.cl/",
                      "Origin": "https://new18.hdhub4u.cl"})
    base = "https://new18.hdhub4u.cl"
    ep = "https://search.pingora.fyi/collections/post/documents/search"

    def page(n):
        r = wget(s, ep, params={"q": "*", "query_by": "post_title",
                                "per_page": 250, "page": n})
        if r is None:
            return None
        try:
            return r.json()
        except Exception:
            return None

    d1 = page(1)
    if not d1 or not d1.get("hits"):
        raise RuntimeError("typesense q=* returned no hits")
    d2 = page(2)
    ids1 = [h["document"].get("id") for h in d1["hits"]]
    if not d2 or [h["document"].get("id") for h in d2["hits"]] == ids1:
        raise RuntimeError("typesense page2 == page1 (page param ignored)")
    found = int(d1.get("found") or 0)
    npages = min((found + 249) // 250, cap // 250)
    print(f"  hdhub4u: found={found} pages={npages}", flush=True)

    t0 = time.time()
    out, seen = [], set()
    for n in range(1, npages + 1):
        d = d1 if n == 1 else (d2 if n == 2 else page(n))
        if not d or not d.get("hits"):
            print(f"    stopped at page {n}: empty", flush=True)
            break
        for h in d["hits"]:
            doc = h["document"]
            key = doc.get("id")
            if not key or key in seen:
                continue
            seen.add(key)
            perm = doc.get("permalink") or ""
            out.append(row("hdhub4u", key, doc.get("post_title") or "",
                           urljoin(base + "/", perm)))
        if n % 10 == 0:
            print(f"    {n}/{npages} pages, {len(out)} docs, "
                  f"{round(time.time() - t0)}s", flush=True)
        if time.time() - t0 > budget:
            print(f"    budget hit at page {n}", flush=True)
            break
    return out


# ---- rtally: Sanity CMS. project/dataset leak in cdn.sanity.io image URLs.
def rtally(budget=BUDGET, cap=CAP):
    import urllib.parse
    s = sess()
    api = "https://o38ds5mw.api.sanity.io/v2021-10-21/data/query/rtally"
    q = ('*[_type in ["movie","dramas"]]{_id,title,"yrs":year[]->title,'
         '"slug":slug.current}')
    r = wget(s, api, params={"query": q})
    if r is None:
        raise RuntimeError("sanity query not 200")
    docs = r.json().get("result") or []
    out, seen = [], set()
    for d in docs[:cap]:
        key = d.get("_id")
        if not key or key in seen:
            continue
        seen.add(key)
        ttl = d.get("title") or (d.get("slug") or "")
        yr = None
        for v in (d.get("yrs") or []):
            m = YEAR.search(str(v))
            if m:
                yr = int(m.group(0)); break
        slug = d.get("slug") or key
        if yr and not re.search(r"\b%d\b" % yr, ttl):
            ttl = f"{ttl} ({yr})"      # year lives in a column otherwise; matcher wants it
        out.append(row("rtally", key, ttl, f"https://rtally.site/post/{slug}", yr))
    print(f"  rtally: {len(docs)} sanity docs", flush=True)
    return out


# ---- skymovies: wap-era PHP. /sitemap.xml is only the newest ~154 movie pages, but
#                 /search.php?search=<letter>&cat=All is a LIKE query that dumps 10-70k
#                 anchors per letter; 36 single-char sweeps reach ~97.5k unique releases.
def skymovies(budget=BUDGET, cap=CAP):
    s = sess()
    base = "https://new6.skymovieshd.clinic"
    seen, t0 = {}, time.time()
    for q in "abcdefghijklmnopqrstuvwxyz0123456789":
        r = fetch(s, f"{base}/search.php?search={q}&cat=All")
        if r is None:
            print(f"    {q}: no response", flush=True)
            continue
        for href in re.findall(r'href=["\']([^"\']*/movie/[^"\']+)', r.text):
            seen.setdefault(unquote(href), True)
        if time.time() - t0 > budget:
            print(f"    budget hit at {q}", flush=True)
            break
    print(f"  skymovies: {len(seen)} unique movie urls in "
          f"{round(time.time() - t0)}s", flush=True)

    rows = []
    for u in sorted(seen):          # sorted: the cap must pick the same rows every run
        if not u.startswith("http"):
            u = base + "/" + u.lstrip("/")
        slug = u.rstrip("/").rsplit("/", 1)[-1]
        stem = re.sub(r"\.html?$", "", slug)
        if len(stem) < 4:
            continue
        rows.append(row("skymovies", slug, slug_title(u), u))
    # only year-bearing rows can ever match, so they win the cap
    rows.sort(key=lambda r: (r["year"] is None,))
    if len(rows) > cap:
        print(f"    capped {len(rows)} -> {cap}", flush=True)
        rows = rows[:cap]
    return rows


# ---- toonstream: /home?page=N really paginates (~17 new series/page, then wraps).
def toonstream(budget=BUDGET, cap=CAP, max_pages=200):
    s = sess()
    out, seen, stale = [], set(), 0
    t0 = time.time()
    for n in range(1, max_pages + 1):
        r = fetch(s, f"https://toonstream.us/home?page={n}")
        if r is None:
            stale += 1
            if stale >= 3:
                break
            continue
        found = re.findall(r'href="(/series/[^"]+|/movie/[^"]+)"', r.text)
        new = 0
        for href in found:
            slug = href.rstrip("/").rsplit("/", 1)[-1]
            if not slug or slug in seen:
                continue
            seen.add(slug); new += 1
            out.append(row("toonstream", slug, slug_title(href),
                           urljoin("https://toonstream.us/", href)))
        if n == 1 and new == 0:
            raise RuntimeError("toonstream /home?page=1 has no series links")
        stale = stale + 1 if new == 0 else 0
        if n % 20 == 0:
            print(f"    page {n}: +{new}, {len(out)} series, {round(time.time()-t0)}s",
                  flush=True)
        if stale >= 3 or len(out) >= cap or time.time() - t0 > budget:
            break
    print(f"  toonstream: {len(out)} series", flush=True)
    return out


# ---- fibwatch: search-only streaming site. Probe the three sitemap paths and record
#               the verbatim refusal instead of pretending a crawl happened.
def fibwatch():
    s = sess()
    notes = []
    for path in ("/sitemap.xml", "/wp-sitemap.xml", "/sitemap_index.xml"):
        try:
            r = s.get("https://fibwatch.art" + path, timeout=40)
            body = re.sub(r"\s+", " ", (r.text or "")[:160]).strip()
            notes.append(f"GET {path} -> {r.status_code} {r.headers.get('content-type','')} "
                         f"{body[:120]!r}")
        except Exception as e:
            notes.append(f"GET {path} -> EXC {type(e).__name__}: {e}")
    raise RuntimeError("fibwatch has no sitemap: " + " | ".join(notes))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vegamoviez", action="store_true")
    ap.add_argument("--movies4u", action="store_true")
    ap.add_argument("--hdhub4u", action="store_true")
    ap.add_argument("--skymovies", action="store_true")
    ap.add_argument("--moviesmod", action="store_true")
    ap.add_argument("--toonstream", action="store_true")
    ap.add_argument("--rtally", action="store_true")
    ap.add_argument("--hindmoviez", action="store_true")
    ap.add_argument("--rogmovies", action="store_true")
    ap.add_argument("--bollyflix", action="store_true")
    ap.add_argument("--dudefilms", action="store_true")
    ap.add_argument("--mlsbd", action="store_true")
    ap.add_argument("--moviesdrive", action="store_true")
    ap.add_argument("--fibwatch", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    if a.vegamoviez:
        t0 = time.time(); rows = vegamoviez(a.workers)
        print(json.dumps({"indexed": put(rows), "seconds": round(time.time() - t0)}))
    if a.movies4u:
        rows = movies4u(); print(json.dumps({"indexed": put(rows)}))
    if a.hdhub4u:
        t0 = time.time(); rows = hdhub4u()
        print(json.dumps({"source": "hdhub4u", "indexed": put(rows, prune=True),
                          "seconds": round(time.time() - t0)}))
    if a.skymovies:
        t0 = time.time(); rows = skymovies()
        print(json.dumps({"source": "skymovies", "indexed": put(rows, prune=True),
                          "seconds": round(time.time() - t0)}))
    if a.moviesmod:
        rows = wp_sitemap("moviesmod", "https://moviesmod.free")
        print(json.dumps({"source": "moviesmod", "indexed": put(rows, prune=True)}))
    if a.toonstream:
        t0 = time.time(); rows = toonstream()
        print(json.dumps({"source": "toonstream", "indexed": put(rows, prune=True),
                          "seconds": round(time.time() - t0)}))
    if a.rtally:
        rows = rtally(); print(json.dumps({"source": "rtally", "indexed": put(rows, prune=True)}))
    for flag, src, base in (("hindmoviez", "hindmoviez", "https://v5.hindmovie.im"),
                            ("rogmovies", "rogmovies", "https://rogmovies.beauty"),
                            ("bollyflix", "bollyflix", "https://new1.bollyflix.tours"),
                            ("dudefilms", "dudefilms", "https://dudefilms.tours"),
                            ("mlsbd", "mlsbd", "https://mlsbd.co"),
                            ("moviesdrive", "moviesdrive", "https://new6.moviesdrive.cyou")):
        if getattr(a, flag):
            t0 = time.time()
            rows = wp_rest(f"{src}", base, workers=a.workers)
            print(json.dumps({"source": src, "indexed": put(rows, prune=True),
                              "seconds": round(time.time() - t0)}))
    if a.fibwatch:
        try:
            fibwatch()
        except RuntimeError as e:
            print(json.dumps({"source": "fibwatch", "indexed": 0, "blocked": str(e)}))
    if a.stats or not any(vars(a)[k] for k in vars(a) if k != "workers"):
        c = sqlite3.connect(DB)
        for src, n in c.execute("select source, count(*) from src_catalogue group by source"):
            print(f"  {src:12s} {n}")


if __name__ == "__main__":
    raise SystemExit(main())
