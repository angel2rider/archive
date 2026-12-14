"""vegamovies -> vcloud.my -> signed r2.dev URL. Headless, no browser.

Domain note: the registry entry ``1vegamovies.shop`` is a **decoy landing page**.
The live site is reached through its own redirect parameter::

    GET https://1vegamovies.shop/?re=vg&t=2   -> 302 -> https://vegamoviez.cv/

That is discovered at runtime by :func:`live_base`, so a domain rotation only
needs a new registry value.

Verified chain (2026-12-13)::

    GET /wp-json/wp/v2/posts?per_page=1                     200  14,278 releases
    GET /ts-search.php?q=endgame                            200  {"found":5,"hits":[...]}
        (the REST `?search=` param is IGNORED by this host -- do not use it)
    GET /download-avengers-endgame-encore-.../              200  (105 KB)
        -> 8 x nexdrive.beer/genxfm<ID>/ with "[3.1GB]" style labels
    GET https://nexdrive.beer/genxfm784776520385/           200  (48 KB)
        -> vcloud.my/<slug> + 8 other mirrors
    GET https://vcloud.my/<slug>                            200  atob(atob('<BLOB>'))
        -> vcloud.my/<slug>?token=<b64>
    GET <that>                                              200  pub-<hash>.r2.dev/<key>?token=<epoch>
    GET <r2.dev>  Range: 0-3145727                          206  3 MiB
        content-range: bytes 0-3145727/3302664546, 1a45dfa3 (Matroska)

Search:
    python scripts/site_vegamovies.py search "endgame"
    python scripts/site_vegamovies.py search "jawan" --limit 5
Resolve:
    python scripts/site_vegamovies.py resolve <film-url>
    python scripts/site_vegamovies.py resolve <film-url> --quality 1080p --verify
Whole chain from a title:
    python scripts/site_vegamovies.py find "Avengers Endgame" --year 2026 --verify
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from curl_cffi import requests  # noqa: E402

import vcloud  # noqa: E402  sibling module

REGISTRY = Path(__file__).resolve().parent.parent / "domains.json"
DEFAULT_BASE = "https://1vegamovies.shop"

#: nexdrive wrapper pages, with the quality label that precedes them
NEXDRIVE_RE = re.compile(
    r'href="(https://nexdrive\.[a-z]+/genxfm[A-Za-z0-9]+/)"[^>]*>', re.I)
#: "[3.1GB]" / "[900MB]" style size tag, taken from the h5 above the button
LABEL_RE = re.compile(r"(2160p|1080p|720p|480p)[^<]{0,80}?\[([\d.]+)\s*([MG]B)\]", re.I)


def _session() -> "requests.Session":
    s = requests.Session(impersonate="chrome")
    s.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    return s


def live_base(session=None, registry: Path = REGISTRY) -> str:
    """Resolve the current live base URL, following the shop's own redirect."""
    s = session or _session()
    seed = DEFAULT_BASE
    if registry.exists():
        try:
            seed = json.loads(registry.read_text()).get("vegamovies", seed)
        except Exception:
            pass
    try:
        r = s.get(seed + "/?re=vg&t=2", timeout=30, allow_redirects=True)
        if r.status_code == 200 and "wp-json" in r.text:
            return f"{urllib.parse.urlsplit(r.url).scheme}://{urllib.parse.urlsplit(r.url).netloc}"
    except Exception:
        pass
    return "https://vegamoviez.cv"


def search(query: str, *, limit: int = 10, session=None, base: str | None = None) -> list[dict]:
    """Typesense proxy in front of the catalogue. Returns newest-first hits."""
    s = session or _session()
    base = base or live_base(s)
    r = s.get(base + "/ts-search.php", params={"q": query}, timeout=30,
              headers={"Referer": base + "/search.html"})
    r.raise_for_status()
    hits = r.json().get("hits", [])
    out = []
    for h in hits[:limit]:
        d = h.get("document", {})
        permalink = d.get("permalink") or ""
        out.append({
            "title": re.sub(r"&#?\w+;", "", d.get("post_title", "")),
            "year": next((c for c in d.get("category", []) if re.fullmatch(r"(19|20)\d\d", c)), ""),
            "imdb_id": d.get("imdb_id", ""),
            "date": d.get("post_date", ""),
            "url": urllib.parse.urljoin(base + "/", permalink.lstrip("/")),
        })
    return out


def films(page_url: str, *, session=None) -> list[dict]:
    """Every nexdrive quality button on a film page, in document order."""
    s = session or _session()
    body = s.get(page_url, timeout=40).text
    urls = list(dict.fromkeys(NEXDRIVE_RE.findall(body)))
    # quality labels live in the <h5> immediately before each button
    labels = []
    for m in NEXDRIVE_RE.finditer(body):
        seg = body[max(0, m.start() - 900):m.start()]
        hits = LABEL_RE.findall(seg)
        labels.append(hits[-1] if hits else ("", "", ""))
    out = []
    for i, u in enumerate(urls):
        q, n, unit = labels[i] if i < len(labels) else ("", "", "")
        size = int(float(n) * (1 << 20 if unit.upper() == "MB" else 1 << 30)) if n else None
        out.append({"quality": q.lower(), "size": size, "wrapper": u})
    return out


def resolve(page_url: str, *, quality: str | None = None, session=None,
            verify: bool = False) -> dict:
    """Film page -> nexdrive wrapper -> vcloud -> signed r2.dev file URL."""
    s = session or _session()
    rows = films(page_url, session=s)
    if not rows:
        raise RuntimeError(f"{page_url}: no nexdrive buttons found")
    pick = rows
    if quality:
        want = quality.lower()
        pick = [r for r in rows if r["quality"] == want]
        if not pick:
            raise RuntimeError(f"{page_url}: no {quality} button "
                               f"(have: {[r['quality'] for r in rows]})")
    row = pick[0]
    res = vcloud.resolve(row["wrapper"], session=s, verify=verify)
    d = res.as_dict()
    d.update({"quality": row["quality"] or quality or "", "wrapper": row["wrapper"],
              "film_page": page_url})
    return d


def find(title: str, *, year: str | None = None, quality: str | None = None,
         session=None, verify: bool = False) -> dict:
    """Title -> search -> best-matching film page -> resolved link."""
    s = session or _session()
    hits = search(title, limit=15, session=s)
    if year:
        hits = [h for h in hits if h["year"] == str(year)] or hits
    if not hits:
        raise RuntimeError(f"no search hits for {title!r}")
    tl = re.sub(r"[^a-z0-9]+", " ", title.lower()).split()
    hits.sort(key=lambda h: -sum(1 for w in tl if w in h["title"].lower()))
    d = resolve(hits[0]["url"], quality=quality, session=s, verify=verify)
    d["title"] = hits[0]["title"]
    return d


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="vegamovies headless resolver")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=10)

    p = sub.add_parser("films")
    p.add_argument("url")

    p = sub.add_parser("resolve")
    p.add_argument("url")
    p.add_argument("--quality")
    p.add_argument("--verify", action="store_true")

    p = sub.add_parser("find")
    p.add_argument("title")
    p.add_argument("--year")
    p.add_argument("--quality")
    p.add_argument("--verify", action="store_true")

    a = ap.parse_args(argv)
    if a.cmd == "search":
        for h in search(a.query, limit=a.limit):
            print(f"{h['date'][:16]:18} {h['year']:5} {h['title'][:78]}")
            print(f"                   {h['url']}")
        return 0
    if a.cmd == "films":
        for f in films(a.url):
            sz = f"{f['size']/1073741824:.2f} GiB" if f["size"] else "?"
            print(f"{f['quality']:8} {sz:>10}  {f['wrapper']}")
        return 0
    try:
        d = (find(a.title, year=a.year, quality=a.quality, verify=a.verify)
             if a.cmd == "find" else
             resolve(a.url, quality=a.quality, verify=a.verify))
    except Exception as exc:
        print(f"FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(d, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
