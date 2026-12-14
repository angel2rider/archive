#!/usr/bin/env python3
"""site_skymovies.py - SkymoviesHD headless source.

Skymovies is not a HubCloud skin and has no JSON API.  It is an old wap-style
PHP catalogue (`/movie/<Slug>-[size].html`) that outsources every file to an
off-site "link taker" board, `howblogs.xyz/<id>`.  Each film page carries two
*separate* link sets:

  * `SERVER 01..06` / `Google Drive Direct Links` -> one howblogs page of generic
    hosts (clicknupload, ddownlod, megaup, 1fichier, frdl, multiup, ...).  Mostly
    dead links and JS/captcha hosts -- treat as a last resort.
  * `1080P WEB-DL LINK` (and similar) -> a *second* howblogs page that carries the
    HubCloud family: `hubcloud.ist|mov/drive/<id>`, `hubdrive.pics|tips/file/<id>`,
    `gdflix.dev|vip/file/<fid>`, `filepress.wiki`.

So the whole site is resolvable with the modules this repo already has.  Verified
reachable chain (2026-12-13)::

    GET https://new6.skymovieshd.clinic/search.php?search=<q>&cat=All        200
    GET /movie/<Slug>-1080p-HDRip-...-[2.6GB].html                           200
        -> <a href='https://howblogs.xyz/77a815'>1080P WEB-DL LINK</a>
    GET https://howblogs.xyz/77a815                                          200
        -> gdflix.dev/file/<fid>   hubcloud.mov/drive/<id>   hubdrive.tips/file/<id>
    scripts/gdflix.resolve(fid)  -> POST /mfile/<fid> action=instant         200
    GET <googleusercontent url>  -> 4 MiB read, matroska

Important: anchors on these pages use **single quotes** (`href='...'`), and the
hrefs often carry a trailing `\\r`, so both quotes and whitespace must be handled.

HubCloud note: on this site the drive-page token is frequently already
`Token Expired` at the gamerxyt step (HubCloud files age out after ~2 months), so
GDFlix is tried first.  GDFlix answered for 5/5 releases tested.

Usage::

    python scripts/site_skymovies.py search "bhootam bhayyam"
    python scripts/site_skymovies.py resolve "bhootam bhayyam" -q 1080p
    python scripts/site_skymovies.py resolve "<movie url>" --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.parse import unquote, urljoin

from curl_cffi import requests as http

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import gdflix                                        # noqa: E402
import hubcloud                                      # noqa: E402
from byteverify import verify as byteverify          # noqa: E402

BASE = "https://new6.skymovieshd.clinic"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

RES_RE = re.compile(r"\b(2160p|4K|1080p|720p|480p)\b", re.I)
SIZE_RE = re.compile(r"\[([\d.]+\s*[KMGT]B)\]", re.I)
MOVIE_RE = re.compile(r"""href=['"](/movie/[^'"]+?\.html)['"]""")
ANCHOR_RE = re.compile(r"""<a\s[^>]*href=['"]([^'"]+)['"][^>]*>(.*?)</a>""", re.S | re.I)
HUBGOOD = ("hubcloud.", "hubdrive.", "gdflix.", "gdlink.")
GDFLIX_RE = re.compile(r'https?://(?:gdflix|gdlink)\.[a-z.]+/file/([A-Za-z0-9]+)', re.I)
HUB_RE = re.compile(r'https?://hub(?:cloud|drive)\.[a-z.]+/(?:drive|file)/[A-Za-z0-9]+', re.I)


def _session() -> http.Session:
    s = http.Session(impersonate="chrome")
    s.headers.update({"User-Agent": UA})
    return s


def _clean(t: str) -> str:
    t = re.sub(r"<[^>]+>", " ", t or "")
    t = t.replace("&amp;", "&").replace("&#038;", "&").replace("&#8211;", "-")
    return re.sub(r"\s+", " ", t).strip()


def title_from_url(url: str) -> str:
    slug = unquote(url.rsplit("/", 1)[-1]).rsplit(".html", 1)[0]
    return slug.replace("-", " ")


def quality_of(label: str) -> str | None:
    m = RES_RE.search(label or "")
    if not m:
        return None
    v = m.group(1).lower()
    return "2160" if v in ("4k", "2160p") else v.rstrip("p")


def size_of(label: str) -> int | None:
    m = SIZE_RE.search(label or "")
    if not m:
        return None
    raw = m.group(1).strip()
    return int(float(re.sub(r"[^\d.]", "", raw)) *
               {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}[raw[-2].upper()])


# ------------------------------------------------------------------ search
def search(query: str, limit: int = 40) -> list[dict]:
    """`/search.php` is the site's own search; no API needed."""
    r = _session().get(f"{BASE}/search.php",
                       params={"search": query, "cat": "All"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"search HTTP {r.status_code}")
    out, seen = [], set()
    for href in MOVIE_RE.findall(r.text):
        url = urljoin(BASE, href)
        if url in seen:
            continue
        seen.add(url)
        out.append({"title": title_from_url(url), "url": url,
                    "quality": quality_of(title_from_url(url)),
                    "size_bytes": size_of(title_from_url(url))})
        if len(out) >= limit:
            break
    return out


def score(query: str, title: str) -> float:
    qtok = set(re.findall(r"[a-z0-9]+", query.lower()))
    ttok = set(re.findall(r"[a-z0-9]+", title.lower()))
    if not qtok:
        return 0.0
    cov = len(qtok & ttok) / len(qtok)
    qy = re.search(r"\b(19|20)\d{2}\b", query)
    ty = re.search(r"\b(19|20)\d{2}\b", title)
    if qy and ty:
        cov += 0.1 if qy.group(0) == ty.group(0) else -0.3
    return round(min(1.0, cov), 3)


# ----------------------------------------------------------------- resolve
def film_buttons(movie_url: str) -> list[dict]:
    """movie page -> [{label, url}] for every off-site howblogs link."""
    r = _session().get(movie_url, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"movie HTTP {r.status_code}")
    out, seen = [], set()
    for m in ANCHOR_RE.finditer(r.text):
        href = m.group(1).strip()
        if "howblogs." not in href:
            continue
        href = urljoin(movie_url, href)
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2)) or href
        out.append({"label": label[:60], "url": href})
    return out


def board_links(board_url: str) -> dict:
    """howblogs page -> {gdflix: [fid], hubcloud: [url], others: [url]}"""
    r = _session().get(board_url, timeout=30)
    body = r.text if r.status_code == 200 else ""
    gd = list(dict.fromkeys(GDFLIX_RE.findall(body)))
    hub = list(dict.fromkeys(u.strip() for u in HUB_RE.findall(body)))
    others = [u.strip() for u in
              re.findall(r"""href=['"](https?://[^'"]+)['"]""", body)
              if not any(g in u for g in HUBGOOD)
              and "howblogs" not in u and "postimg" not in u]
    return {"gdflix": gd, "hubcloud": hub,
            "others": list(dict.fromkeys(others))[:8], "status": r.status_code}


def resolve(query: str, quality: str | None = None, *, do_verify: bool = True) -> dict:
    if query.startswith("http"):
        movie_url, matches = query, []
    else:
        matches = search(query)
        if not matches:
            return {"error": "no search hits", "query": query}
        if quality:
            want = quality_of(quality) or quality
            narrowed = [m for m in matches if m["quality"] == want]
            matches = narrowed or matches
        for m in matches:
            m["score"] = score(query, m["title"])
        matches.sort(key=lambda m: m["score"], reverse=True)
        movie_url = matches[0]["url"]

    boards = film_buttons(movie_url)
    rows = []
    for board in boards:
        row = dict(board, gdflix=[], hubcloud=[], direct_url=None,
                   error=None, verified=None)
        try:
            info = board_links(board["url"])
            row["gdflix"], row["hubcloud"] = info["gdflix"], info["hubcloud"]
            row["others"] = info["others"]
        except Exception as e:                          # noqa: BLE001
            row["error"] = f"board: {e}"
            rows.append(row)
            continue

        # GDFlix first: HubCloud files here age out ("Token Expired" at gamerxyt)
        if row["gdflix"]:
            try:
                mint = gdflix.resolve(row["gdflix"][0])
                row["direct_url"] = mint["direct_url"]
                row["via"] = f"gdflix {mint['host']}"
                if do_verify:
                    p = gdflix.probe(mint["direct_url"], mib=2)
                    row["verified"] = {"ok": p["container"] == "matroska",
                                       "status": p["status"], "container": p["container"],
                                       "bytes_read": p["got_bytes"],
                                       "total_size": p["total_bytes"],
                                       "speed_mib_s": p["mib_per_s"], "note": ""}
                    row["magic_hex"] = p["head"]
            except Exception as e:                      # noqa: BLE001
                row["error"] = f"gdflix: {e}"
        if not row.get("direct_url") and row["hubcloud"]:
            try:
                res = hubcloud.resolve(row["hubcloud"][0])
                row["direct_url"] = res.direct_url
                row["via"] = f"hubcloud {res.host}"
                if do_verify:
                    v = byteverify(res.direct_url)
                    row["verified"] = {k: v[k] for k in
                                       ("ok", "status", "container", "magic_hex",
                                        "bytes_read", "total_size", "speed_mib_s", "note")}
            except Exception as e:                      # noqa: BLE001
                row["error"] = (row.get("error") or "") + f" | hubcloud: {e}"
        rows.append(row)

    return {"query": query, "movie": movie_url, "matches": matches[:5],
            "boards": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SkymoviesHD headless source")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("search"); p.add_argument("query")
    p = sub.add_parser("resolve"); p.add_argument("query")
    p.add_argument("-q", "--quality"); p.add_argument("--no-verify", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "search":
        for m in search(a.query):
            print(f"  {m['quality'] or '?':5} {m['title'][:90]}\n        {m['url']}")
        return 0

    res = resolve(a.query, a.quality, do_verify=not a.no_verify)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if any(b.get("direct_url") for b in res.get("boards", [])) else 1


if __name__ == "__main__":
    raise SystemExit(main())
