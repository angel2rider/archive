#!/usr/bin/env python3
"""site_mlsbd.py - MLSBD (mlsbd.co) headless source.

MLSBD is a plain WordPress site with the REST API left open, and it "stores" links
rather than files: every download button is a `savelinks.me/view/<id>` wrapper that
resolves to a GDFlix or FilePress page.  Two hops, both already solved in this repo.

Verified chain (2026-12-13)::

    GET https://mlsbd.co/wp-json/wp/v2/search?search=<q>        200  (title+url, no key)
    GET <post permalink>                                        200  anchors
        -> <a href="https://savelinks.me/view/<id>">Download in 1080p quality</a>
    GET https://savelinks.me/view/<id>                           200  "View Links"
        -> <a href="https://gdflix.dev/file/<fid>">
        -> <a href="https://new1.filepress.baby/file/<id>">     (dead - JS SPA, see below)
    gdflix.resolve(fid)  -> POST /mfile/<fid> action=instant, action_token=""
                                                        200  {"url": googleusercontent}
    GET <that url>                                      200  4 MiB read, matroska

FilePress stays out of scope: `new1.filepress.baby/file/<id>` is a 1.4 KB "FileBee"
SPA and the documented `/api/file/<id>` bypass returns HTML instead of JSON, exactly as
recorded in SOURCES.md.  GDFlix covers the same release, so nothing is lost.

Usage::

    python scripts/site_mlsbd.py search "avatar last airbender"
    python scripts/site_mlsbd.py resolve "avatar last airbender" -q 1080p
    python scripts/site_mlsbd.py resolve "<mlsbd post url>" -q 720p --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.parse import quote

from curl_cffi import requests as http

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import gdflix                                        # noqa: E402
from byteverify import verify as byteverify          # noqa: E402

BASE = "https://mlsbd.co"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
RES_RE = re.compile(r"\b(2160p|4K|1080p|720p|480p|360p)\b", re.I)
SAVELINKS_RE = re.compile(r'https?://savelinks\.me/view/[A-Za-z0-9]+')
GDFLIX_RE = re.compile(r'https?://(?:gdflix|gdlink)\.[a-z.]+/file/([A-Za-z0-9]+)', re.I)
FILEPRESS_RE = re.compile(r'https?://[a-z0-9.]*filepress\.[a-z.]+/file/[A-Za-z0-9]+', re.I)


def _session() -> http.Session:
    s = http.Session(impersonate="chrome")
    s.headers.update({"User-Agent": UA})
    return s


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text.replace("&#8211;", "-").replace("&#038;", "&")
                  .replace("&amp;", "&")).strip()


# ------------------------------------------------------------------ search
def search(query: str, limit: int = 10) -> list[dict]:
    """WP REST search -> [{title, url}]"""
    r = _session().get(f"{BASE}/wp-json/wp/v2/search",
                       params={"search": query, "per_page": limit}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"search HTTP {r.status_code}: {r.text[:200]}")
    return [{"title": _clean(x.get("title", "")), "url": x.get("url", "")}
            for x in r.json() if x.get("url")]


def quality_of(label: str) -> str | None:
    m = RES_RE.search(label or "")
    if not m:
        return None
    v = m.group(1).lower()
    return "2160" if v in ("4k", "2160p") else v.rstrip("p")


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
def page_links(post_url: str) -> list[dict]:
    """post page -> [{label, quality, wrapper}] for each savelinks wrapper."""
    r = _session().get(post_url, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"post HTTP {r.status_code}")
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="(https?://savelinks\.me/view/[A-Za-z0-9]+)"'
                         r'[^>]*>(.*?)</a>', r.text, re.S):
        url, label = m.group(1), _clean(m.group(2))
        if url in seen:
            continue
        seen.add(url)
        out.append({"label": label or url, "quality": quality_of(label), "wrapper": url})
    # fall back to bare hrefs when the anchor text carried no quality word
    if not out:
        for url in dict.fromkeys(SAVELINKS_RE.findall(r.text)):
            out.append({"label": url.rsplit("/", 1)[-1], "quality": None, "wrapper": url})
    return out


def unwrap(wrapper_url: str) -> dict:
    """savelinks.me/view/<id> -> {gdflix: [...], filepress: [...], hosts: [...]}"""
    r = _session().get(wrapper_url, timeout=30)
    body = r.text if r.status_code == 200 else ""
    return {
        "status": r.status_code,
        "gdflix": list(dict.fromkeys(f"https://gdflix.dev/file/{m}"
                                     for m in GDFLIX_RE.findall(body))),
        "filepress": list(dict.fromkeys(FILEPRESS_RE.findall(body))),
    }


def resolve(query: str, quality: str | None = None, *, do_verify: bool = True) -> dict:
    """query or post URL -> minted direct URL per quality, optionally byte-verified."""
    if query.startswith("http"):
        post_url, matches = query, []
    else:
        matches = search(query)
        if not matches:
            return {"error": "no search hits", "query": query}
        for m in matches:
            m["score"] = score(query, m["title"])
        matches.sort(key=lambda m: m["score"], reverse=True)
        post_url = matches[0]["url"]

    links = page_links(post_url)
    if quality:
        want = quality_of(quality) or quality
        picked = [l for l in links if l["quality"] == want]
        if picked:
            links = picked

    rows = []
    for link in links:
        row = dict(link, gdflix=[], filepress=[], error=None, verified=None)
        try:
            unwrapped = unwrap(link["wrapper"])
            row["gdflix"] = unwrapped["gdflix"]
            row["filepress"] = unwrapped["filepress"]
        except Exception as e:                        # noqa: BLE001
            row["error"] = f"unwrap: {e}"
            rows.append(row)
            continue
        if row["gdflix"]:
            try:
                mint = gdflix.resolve(row["gdflix"][0])
                row["direct_url"] = mint["direct_url"]
                row["gdflix_host"] = mint["host"]
                if do_verify:
                    v = byteverify(mint["direct_url"], want_range=False)
                    row["verified"] = {k: v[k] for k in
                                       ("ok", "status", "container", "magic_hex",
                                        "bytes_read", "total_size", "speed_mib_s", "note")}
            except gdflix.GdflixError as e:
                row["error"] = f"gdflix: {e}"
        rows.append(row)

    return {"query": query, "post": post_url, "matches": matches[:5], "links": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="MLSBD headless source")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("search"); p.add_argument("query")
    p = sub.add_parser("resolve"); p.add_argument("query")
    p.add_argument("-q", "--quality"); p.add_argument("--no-verify", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "search":
        for m in search(a.query):
            print(f"  {score(a.query, m['title']):.2f}  {m['title'][:100]}\n        {m['url']}")
        return 0

    res = resolve(a.query, a.quality, do_verify=not a.no_verify)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if any(r.get("direct_url") for r in res.get("links", [])) else 1


if __name__ == "__main__":
    raise SystemExit(main())
