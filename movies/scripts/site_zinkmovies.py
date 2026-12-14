#!/usr/bin/env python3
"""site_zinkmovies.py - ZinkMovies headless source.

The registry still lists `new6.zinkmovies.mobi`, but that host is now a pure
redirector: every path answers `301/302 -> https://new3.zinkmovies.casa/`.  Following
it gets us to a plain WordPress site with the REST API open.

Chain (verified 2026-12-13)::

    GET https://new3.zinkmovies.casa/wp-json/wp/v2/search?search=<q>     200
    GET <post permalink>                                                 200
        -> <a href="/file-dl/<hash>/">720p 10BIT HEVC [661.13 MB]</a>     (one per quality)
    GET https://new3.zinkmovies.casa/file-dl/<hash>/                     200
        -> <a href="https://hubcloud.mov/drive/<id>">                     (inside .server-buttons)
    scripts/hubcloud.resolve()  -> gamerxyt.com/hubcloud.php -> signed R2 -> matroska

The `/file-dl/` page also carries a JS "md_resolve_hubcloud" AJAX helper
(`wp-admin/admin-ajax.php`) that pre-resolves extra mirrors, but it is not needed: the
plain `hubcloud.mov/drive/<id>` anchor on the same page is the whole chain.  The site
also emits GDFlix buttons further down (hidden by its own JS until load).

Usage::

    python scripts/site_zinkmovies.py search "fall deadpoint"
    python scripts/site_zinkmovies.py resolve "fall deadpoint" -q 2160p
    python scripts/site_zinkmovies.py resolve "<post url>" -q 1080p --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

from curl_cffi import requests as http

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import hubcloud                                      # noqa: E402
from byteverify import verify as byteverify          # noqa: E402

REGISTRY = "https://new6.zinkmovies.mobi"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
RES_RE = re.compile(r"\b(2160p|4K|1080p|720p|480p|360p)\b", re.I)
FILEDL_RE = re.compile(r'href="(https?://[^"]+?/file-dl/[^"]+|/file-dl/[^"]+)"'
                       r'[^>]*>(.*?)</a>', re.S)
HUB_RE = re.compile(r'https://hubcloud\.[a-z]+/drive/[A-Za-z0-9]+', re.I)
SIZE_RE = re.compile(r"\[([\d.]+\s*[KMGT]B)\]", re.I)

_live: str | None = None


def _session() -> http.Session:
    s = http.Session(impersonate="chrome")
    s.headers.update({"User-Agent": UA})
    return s


def live_base() -> str:
    """Follow the registry host's redirect to whichever newN domain is live."""
    global _live
    if _live:
        return _live
    base = REGISTRY
    try:
        r = _session().get(REGISTRY + "/", timeout=25, allow_redirects=True)
        if r.status_code == 200:
            u = str(r.url)
            base = f"{u.split('/')[0]}//{u.split('/')[2]}"
    except Exception:                                   # noqa: BLE001
        pass
    try:
        with open(os.path.join(ROOT, "domains.json")) as f:
            base = base or json.load(f)["zinkmovies"].rstrip("/")
    except Exception:                                   # noqa: BLE001
        pass
    _live = base.rstrip("/")
    return _live


def _clean(t: str) -> str:
    t = re.sub(r"<[^>]+>", " ", t or "")
    t = (t.replace("&#8211;", "-").replace("&#038;", "&").replace("&amp;", "&")
          .replace("&#215;", "x"))
    return re.sub(r"\s+", " ", t).strip()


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
    n = float(re.sub(r"[^\d.]", "", m.group(1)))
    mult = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}[m.group(1).strip()[-2].upper()]
    return int(n * mult)


# ------------------------------------------------------------------ search
def search(query: str, limit: int = 10) -> list[dict]:
    r = _session().get(f"{live_base()}/wp-json/wp/v2/search",
                       params={"search": query, "per_page": limit}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"search HTTP {r.status_code}: {r.text[:160]}")
    return [{"title": _clean(x.get("title", "")), "url": x.get("url", "")}
            for x in r.json() if x.get("url")]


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
def quality_pages(post_url: str) -> list[dict]:
    """post -> [{label, quality, size_bytes, url}] for each /file-dl/<hash>/ gate."""
    r = _session().get(post_url, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"post HTTP {r.status_code}")
    base = live_base()
    out, seen = [], set()
    for m in FILEDL_RE.finditer(r.text):
        href, label = m.group(1), _clean(m.group(2))
        if href.startswith("/"):
            href = base + href
        if href in seen:
            continue
        seen.add(href)
        # the anchor text is like "720p 10BIT HEVC [661.13 MB]"
        out.append({"label": label[:80], "quality": quality_of(label),
                    "size_bytes": size_of(label), "url": href})
    return out


def resolve(query: str, quality: str | None = None, *, do_verify: bool = True) -> dict:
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

    pages = quality_pages(post_url)
    if quality:
        want = quality_of(quality) or quality
        pages = [p for p in pages if p["quality"] == want] or pages

    rows = []
    for p in pages:
        row = dict(p, hubcloud=None, direct_url=None, error=None, verified=None)
        try:
            gate = _session().get(p["url"], timeout=30)
            hubs = list(dict.fromkeys(HUB_RE.findall(gate.text)))
            row["hubcloud"] = hubs[0] if hubs else None
            if not hubs:
                row["error"] = "no hubcloud link on /file-dl/ page"
                rows.append(row)
                continue
            res = hubcloud.resolve(hubs[0])
            row["direct_url"] = res.direct_url
            row["filename"] = res.filename
            row["size"] = res.size
            if do_verify:
                v = byteverify(res.direct_url, headers={"Referer": "https://hubcloud.mov/"})
                row["verified"] = {k: v[k] for k in
                                   ("ok", "status", "container", "magic_hex",
                                    "bytes_read", "total_size", "speed_mib_s", "note")}
        except Exception as e:                          # noqa: BLE001
            row["error"] = f"{type(e).__name__}: {e}"[:200]
        rows.append(row)

    rows.sort(key=lambda r: int(r["quality"] or 0), reverse=True)
    return {"query": query, "post": post_url, "matches": matches[:5], "qualities": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ZinkMovies headless source")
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
    return 0 if any(r.get("direct_url") for r in res.get("qualities", [])) else 1


if __name__ == "__main__":
    raise SystemExit(main())
