"""bollyflix -> dl.fastdlserver.site -> GDFlix -> direct Google URL. Headless.

bollyflix publishes **two** links per quality rung:

* `🚀 Google Drive` -> `https://dl.fastdlserver.site/?id=<b64>&type=file`
* `🔗 Download Links` -> `https://linksmod.top/view/<code>`  (second mirror list)

`dl.fastdlserver.site` is only a redirector into the already-proven GDFlix chain::

    GET https://dl.fastdlserver.site/?id=<b64>&type=file        302
     -> GET https://gdflix.dev/file/<fid>                       302
     -> GET https://new11.gdflix.io/file/<fid>                  200
     -> POST https://new11.gdflix.io/mfile/<fid>  action=instant&key=<40hex>&action_token=
        {"error":false,"url":"https://video-downloads.googleusercontent.com/..."}

So this site needs **zero new crypto** - it is `scripts/gdflix.py` verbatim. The only
site-specific code is finding the quality buttons.

Verified chain (2026-12-13)::

    GET /wp-json/wp/v2/posts?search=jawan      200  x-wp-total: 11
    GET /tarzan-jane-2002-dual-audio-.../      200  (130,415 B)
        -> 5 x h5 label + 2 anchors each
    dl.fastdlserver.site 302 -> gdflix.dev 302 -> new11.gdflix.io 200
    POST /mfile/nKZ9v0nm1QwNsl2                200  {"error":false,...}
    GET  <googleusercontent>                   200  4,209,809 B
        content-type video/mkv, magic 1a45dfa3, total 1,424,888,195 B

**Delivery caveat** (from SOURCES.md §2): the minted Google URL is bound to the IP +
session that minted it, and dies when that file's Google quota is exhausted (shows as
HTTP 400). Mint inside the process that downloads.

CLI::
    python scripts/site_bollyflix.py search "jawan"
    python scripts/site_bollyflix.py films  <film-url>
    python scripts/site_bollyflix.py resolve <film-url> --quality 1080p --verify
    python scripts/site_bollyflix.py find "Jawan" --quality 720p --verify
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from curl_cffi import requests  # noqa: E402

import gdflix  # noqa: E402

BASE = "https://new1.bollyflix.tours"
FASTDL_RE = re.compile(r'href="(https://dl\.fastdlserver\.site/\?id=[^"]+)"')
LINKSMOD_RE = re.compile(r'href="(https://linksmod\.top/view/[A-Za-z0-9]+)"')
H5_RE = re.compile(r"<h5[^>]*>(.*?)</h5>", re.S)
SIZE_TAG_RE = re.compile(r"\[(\d+(?:\.\d+)?)\s*([MG]B)\]", re.I)
QUALITY_TAG_RE = re.compile(r"\b(2160p|1440p|1080p|720p|480p|360p)\b", re.I)


def _session():
    s = requests.Session(impersonate="chrome")
    s.headers.update({"Accept-Language": "en-US,en;q=0.9"})
    return s


def search(query: str, *, limit: int = 10, session=None, base: str = BASE) -> list[dict]:
    s = session or _session()
    r = s.get(base.rstrip("/") + "/wp-json/wp/v2/posts",
              params={"search": query, "per_page": limit,
                      "_fields": "id,title,link,date"}, timeout=30)
    r.raise_for_status()
    return [{"title": re.sub(r"&#?\w+;", "", p["title"]["rendered"]),
             "date": p.get("date", ""), "url": p["link"]} for p in r.json()]


def films(page_url: str, *, session=None) -> list[dict]:
    """Quality rungs on a film page, each with its fastdl (gdflix) + linksmod links."""
    s = session or _session()
    body = s.get(page_url, timeout=40).text

    # Walk the document: each h5 introduces one rung, whose two anchors follow it.
    rungs, pending = [], []
    for m in re.finditer(r"<h5[^>]*>(.*?)</h5>|href=\"(https://(?:dl\.fastdlserver\.site|"
                         r"linksmod\.top)[^\"]+)\"", body, re.S):
        if m.group(1) is not None:
            label = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip()
            q = QUALITY_TAG_RE.findall(label)
            sz = SIZE_TAG_RE.findall(label)
            n, unit = sz[-1] if sz else ("", "")
            pending.append({
                "label": label,
                "quality": (q[-1] if q else "").lower(),
                "size": int(float(n) * (1 << 20 if unit.upper() == "MB" else 1 << 30)) if n else None,
                "fastdl": "", "linksmod": "",
            })
        else:
            url = m.group(2)
            if not pending:
                continue
            key = "fastdl" if "fastdlserver" in url else "linksmod"
            pending[-1][key] = url
            if pending[-1]["fastdl"] and pending[-1]["linksmod"]:
                rungs.append(pending.pop())
    rungs.extend(pending)
    return [r for r in rungs if r["fastdl"] or r["linksmod"]]


def gdflix_fid(fastdl_url: str, *, session=None) -> str:
    """Follow the fastdlserver redirect to a gdflix file id (no download)."""
    s = session or _session()
    r = s.get(fastdl_url, timeout=40, allow_redirects=True)
    for h in [x.url for x in r.history] + [r.url]:
        m = re.search(r"/file/([A-Za-z0-9]+)", h)
        if m:
            return m.group(1)
    raise RuntimeError(f"{fastdl_url}: no gdflix file id in the redirect chain "
                       f"({[x.status_code for x in r.history]} -> {r.status_code} {r.url[:70]})")


def resolve(page_url: str, *, quality: str | None = None, session=None,
            verify: bool = False) -> dict:
    s = session or _session()
    rows = films(page_url, session=s)
    if not rows:
        raise RuntimeError(f"{page_url}: no download rungs found")
    pick = rows
    if quality:
        pick = [r for r in rows if r["quality"] == quality.lower()]
        if not pick:
            raise RuntimeError(f"{page_url}: no {quality} rung "
                               f"(have: {sorted({r['quality'] for r in rows})})")
    row = pick[0]
    if not row["fastdl"]:
        raise RuntimeError(f"{page_url}: rung {row['label']!r} has no fastdl link")
    fid = gdflix_fid(row["fastdl"], session=s)
    g = gdflix.resolve(fid, session=s)
    if verify:
        g["probe"] = gdflix.probe(g["direct_url"], session=s)
    g.update({"quality": row["quality"], "size_label": row["size"],
              "label": row["label"], "film_page": page_url,
              "linksmod": row["linksmod"]})
    return g


def find(title: str, *, year: str | None = None, quality: str | None = None,
         session=None, verify: bool = False) -> dict:
    s = session or _session()
    hits = search(title, limit=15, session=s)
    if year:
        hits = [h for h in hits if str(year) in h["url"]] or hits
    if not hits:
        raise RuntimeError(f"no search hits for {title!r}")
    tl = re.sub(r"[^a-z0-9]+", " ", title.lower()).split()
    hits.sort(key=lambda h: -sum(1 for w in tl if w in h["title"].lower()))
    d = resolve(hits[0]["url"], quality=quality, session=s, verify=verify)
    d["title"] = hits[0]["title"]
    return d


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="bollyflix headless resolver (gdflix backend)")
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
            print(f"{f['quality']:8} {sz:>10}  {f['label'][:62]}")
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
