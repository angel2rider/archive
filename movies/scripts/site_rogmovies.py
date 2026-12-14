"""rogmovies -> nexdrive.beer -> vcloud.my -> signed R2 URL. Headless.

rogmovies is a **WordPress** site on the same nexdrive/vcloud skin as vegamovies,
so the whole resolution is `vcloud.py` + the shared `film_buttons()` helper.

Verified chain (2026-12-13)::

    GET /wp-json/wp/v2/posts?search=jawan                 200  x-wp-total: 10
        (REST ?search= DOES filter here -- unlike vegamoviez.cv -- but
         /wp-json/wp/v2/search still returns 403, so use posts?search=)
    GET /download-<slug>/                                 200  film page
        -> 3 x nexdrive.beer/genxfm<ID>/ with "[1.5GB/E]" style labels
    GET https://nexdrive.beer/genxfm<ID>/                  200
        -> vcloud.my/<slug> + alternates
    GET https://vcloud.my/<slug>                           200  atob(atob(BLOB))
    GET https://vcloud.my/<slug>?token=<b64>               200  signed r2
    GET <r2>  Range: 0-3145727                             206  3 MiB, 1a45dfa3

CLI::
    python scripts/site_rogmovies.py search "jawan"
    python scripts/site_rogmovies.py films  <film-url>
    python scripts/site_rogmovies.py resolve <film-url> --quality 1080p --verify
    python scripts/site_rogmovies.py find "Hai Jawani" --quality 720p --verify
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from curl_cffi import requests  # noqa: E402

import vcloud  # noqa: E402

BASE = "https://rogmovies.beauty"


def _session():
    s = requests.Session(impersonate="chrome")
    s.headers.update({"Accept-Language": "en-US,en;q=0.9",
                      "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    return s


def search(query: str, *, limit: int = 10, session=None, base: str = BASE) -> list[dict]:
    return vcloud.wp_search(base, query, limit=limit, session=session or _session())


def films(page_url: str, *, session=None) -> list[dict]:
    return vcloud.film_buttons(page_url, session=session or _session())


def resolve(page_url: str, *, quality: str | None = None, session=None,
            verify: bool = False) -> dict:
    s = session or _session()
    rows = films(page_url, session=s)
    if not rows:
        raise RuntimeError(f"{page_url}: no nexdrive buttons found")
    pick = rows
    if quality:
        pick = [r for r in rows if r["quality"] == quality.lower()]
        if not pick:
            raise RuntimeError(f"{page_url}: no {quality} button "
                               f"(have: {sorted({r['quality'] for r in rows})})")
    row = pick[0]
    d = vcloud.resolve(row["wrapper"], session=s, verify=verify).as_dict()
    d.update({"quality": row["quality"] or quality or "", "wrapper": row["wrapper"],
              "film_page": page_url})
    return d


def find(title: str, *, year: str | None = None, quality: str | None = None,
         session=None, verify: bool = False) -> dict:
    s = session or _session()
    hits = search(title, limit=15, session=s)
    if year:
        hits = [h for h in hits if year in h["url"] or year in h["title"]] or hits
    if not hits:
        raise RuntimeError(f"no search hits for {title!r}")
    tl = re.sub(r"[^a-z0-9]+", " ", title.lower()).split()
    hits.sort(key=lambda h: -sum(1 for w in tl if w in h["title"].lower()))
    d = resolve(hits[0]["url"], quality=quality, session=s, verify=verify)
    d["title"] = hits[0]["title"]
    return d


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="rogmovies headless resolver")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("search"); p.add_argument("query"); p.add_argument("--limit", type=int, default=10)
    p = sub.add_parser("films"); p.add_argument("url")
    p = sub.add_parser("resolve"); p.add_argument("url"); p.add_argument("--quality"); p.add_argument("--verify", action="store_true")
    p = sub.add_parser("find"); p.add_argument("title"); p.add_argument("--year"); p.add_argument("--quality"); p.add_argument("--verify", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "search":
        for h in search(a.query, limit=a.limit):
            print(f"{h['date'][:16]:18} {h['title'][:76]}")
            print(f"                   {h['url']}")
        return 0
    if a.cmd == "films":
        for f in films(a.url):
            sz = f"{f['size']/1073741824:.2f} GiB" if f["size"] else "?"
            print(f"{f['quality']:8} {sz:>10}  {f['wrapper']}")
        return 0
    try:
        d = (find(a.title, year=a.year, quality=a.quality, verify=a.verify) if a.cmd == "find"
             else resolve(a.url, quality=a.quality, verify=a.verify))
    except Exception as exc:
        print(f"FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(d, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
