"""dudefilms -> dflinks.cc -> HubCloud -> signed R2 URL. Headless.

Two clean hops, both already solved by existing modules::

    GET https://dudefilms.tours/<slug>/                     200  (177,862 B)
        -> <h4>...480p [420MB]</h4> then a "Download Link" anchor
    GET https://dflinks.cc/archives/<id>                    200  (121,770 B)
        -> HubCloud(Fast-Server)  https://hubcloud.mov/drive/<drive_id>
        -> G-Drive (Login)        https://gdflix.vip/file/<fid>
        -> FXShare / FileBee / gofile / multicloudlinks  (alternates)
    GET https://hubcloud.mov/drive/<drive_id>               200  -> gamerxyt generate page
    GET https://gamerxyt.com/hubcloud.php?...               200  -> pre-signed AWS SigV4
    GET <r2.cloudflarestorage.com/hub/...>  Range: 0-3145727  206  3 MiB

Steps 3-5 are `scripts/hubcloud.py` verbatim; `gdflix.vip/file/<fid>` is
`scripts/gdflix.py` verbatim. No new crypto anywhere.

Verified chain (2026-12-13)::

    Fall 2: Deadpoint (2026) 1080p
    drive_id qukn0ejiebroeek
    -> https://546c8ffdbedbf139564599cac30e9eca.r2.cloudflarestorage.com/hub/1554e06c...
    206, content-range bytes 0-3355443/3129922513, magic 1a45dfa3

CLI::
    python scripts/site_dudefilms.py search "jawan"
    python scripts/site_dudefilms.py films  <film-url>
    python scripts/site_dudefilms.py resolve <film-url> --quality 1080p --verify
    python scripts/site_dudefilms.py find "Fall 2" --quality 1080p --verify
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from curl_cffi import requests  # noqa: E402

import gdflix  # noqa: E402
import hubcloud  # noqa: E402

BASE = "https://dudefilms.tours"
DFLINKS_RE = re.compile(r'href="(https://dflinks\.cc/archives/\d+)"')
HUB_RE = re.compile(r'(https://hubcloud\.[a-z]+/drive/[A-Za-z0-9]+)')
GDFLIX_RE = re.compile(r'(https://(?:gdflix|gdlink)\.[a-z.]+/file/[A-Za-z0-9]+)')
H4_RE = re.compile(r"<h4[^>]*>(.*?)</h4>", re.S)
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
    """Each `<h4>` label on the film page paired with the dflinks page after it."""
    s = session or _session()
    body = s.get(page_url, timeout=40).text
    out = []
    for m in re.finditer(r"<h4[^>]*>(.*?)</h4>|<a[^>]+href=\"(https://dflinks\.cc/archives/\d+)\"",
                         body, re.S):
        if m.group(1) is not None:
            label = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip()
            q = QUALITY_TAG_RE.findall(label)
            sz = SIZE_TAG_RE.findall(label)
            n, unit = sz[-1] if sz else ("", "")
            out.append({"label": label,
                        "quality": (q[-1] if q else "").lower(),
                        "size": int(float(n) * (1 << 20 if unit.upper() == "MB" else 1 << 30)) if n else None,
                        "dflinks": ""})
        elif out and not out[-1]["dflinks"]:
            out[-1]["dflinks"] = m.group(2)
    return [r for r in out if r["dflinks"]]


def mirrors(dflinks_url: str, *, session=None) -> dict:
    """The hub mirrors on a dflinks.cc archive page."""
    s = session or _session()
    body = s.get(dflinks_url, timeout=40).text
    title = re.search(r"<title[^>]*>(.*?)</title>", body, re.S)
    return {
        "title": re.sub(r"\s+", " ", title.group(1)).strip() if title else "",
        "hubcloud": list(dict.fromkeys(HUB_RE.findall(body))),
        "gdflix": list(dict.fromkeys(GDFLIX_RE.findall(body))),
    }


def resolve(page_url: str, *, quality: str | None = None, session=None,
            verify: bool = False) -> dict:
    s = session or _session()
    rows = films(page_url, session=s)
    if not rows:
        raise RuntimeError(f"{page_url}: no dflinks buttons found")
    pick = rows
    if quality:
        pick = [r for r in rows if r["quality"] == quality.lower()]
        if not pick:
            raise RuntimeError(f"{page_url}: no {quality} rung "
                               f"(have: {sorted({r['quality'] for r in rows})})")
    row = pick[0]
    m = mirrors(row["dflinks"], session=s)
    note = ""
    if m["hubcloud"]:
        try:
            res = hubcloud.resolve(m["hubcloud"][0], session=s, verify=verify)
        except hubcloud.HubCloudError as exc:
            note = f"hubcloud failed ({exc}); fell back to gdflix"
        else:
            d = res.as_dict()
            d.update({"quality": row["quality"], "size_label": row["size"],
                      "label": row["label"], "film_page": page_url,
                      "dflinks": row["dflinks"], "backend": "hubcloud"})
            return d
    if not m["gdflix"]:
        raise RuntimeError(f"{row['dflinks']}: no hubcloud and no gdflix link")
    g = gdflix.resolve(m["gdflix"][0], session=s)
    g.update({"quality": row["quality"], "size_label": row["size"], "label": row["label"],
              "film_page": page_url, "dflinks": row["dflinks"],
              "backend": "gdflix", "notes": [note] if note else []})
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
    ap = argparse.ArgumentParser(description="dudefilms headless resolver (hubcloud backend)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("search"); p.add_argument("query"); p.add_argument("--limit", type=int, default=10)
    p = sub.add_parser("films"); p.add_argument("url")
    p = sub.add_parser("mirrors"); p.add_argument("dflinks_url")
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
            print(f"{f['quality']:8} {sz:>10}  {f['dflinks']}  {f['label'][:52]}")
        return 0
    if a.cmd == "mirrors":
        print(json.dumps(mirrors(a.dflinks_url), indent=2))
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
