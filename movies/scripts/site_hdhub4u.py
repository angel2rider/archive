#!/usr/bin/env python3
"""site_hdhub4u.py - HDHub4u headless source, current as of 2026-12-13.

This is deliberately a *thin* layer.  All of the real resolution work stays in
`hdhub4u_bypass.py` (movie page -> hubdrive/hubcdn/greenmotors -> hubcloud ->
gamerxyt -> signed R2) and `scripts/byteverify.py`; this file only adds the two
things that rotted on the 2026-12-13 domain rotation:

  * **search**. `?s=` now 302s to the homepage, and `/wp-json/` answers
    `403 {"code":"rest_disabled"}`.  The site's own search UI is a JS shell at
    `/search.html` that queries an open Typesense proxy; we call that proxy
    directly.  No browser, no API key.

        GET https://search.pingora.fyi/collections/post/documents/search
            ?q=<query>&query_by=post_title,category,stars,director,imdb_id
            &sort_by=sort_by_date:desc&limit=15&page=1
        -> {"hits":[{"document":{"post_title","permalink","imdb_id","post_date"}}]}

  * **verification**. Resolved R2 links are checked with a 3 MiB early-break
    range GET, not trusted on faith.

Usage::

    python scripts/site_hdhub4u.py search "avatar aang"
    python scripts/site_hdhub4u.py resolve "avatar aang" -q 1080p
    python scripts/site_hdhub4u.py resolve "tt18259538" -q 4K --json
    python scripts/site_hdhub4u.py verify <url>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.parse import quote, urlparse

from curl_cffi import requests as http

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from byteverify import verify as byteverify          # noqa: E402
from hdhub4u_bypass import (                          # noqa: E402
    HDHub4u, clean_text, normalize_title, parse_size_label, pick_best,
    quality_res,
)

SEARCH_API = "https://search.pingora.fyi/collections/post/documents/search"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def domain() -> str:
    """Live domain from the repo registry (falls back to the known-good one)."""
    try:
        with open(os.path.join(ROOT, "domains.json")) as f:
            return json.load(f)["hdhub4u"].rstrip("/")
    except Exception:                                   # noqa: BLE001
        return "https://new18.hdhub4u.cl"


# ------------------------------------------------------------------ search
def search(query: str, limit: int = 15, domain_override: str | None = None) -> list[dict]:
    """Title search via the site's own Typesense proxy. -> [{title,url,imdb_id,date}]"""
    host = (domain_override or domain()).rstrip("/")
    params = {
        "q": query,
        "query_by": "post_title,category,stars,director,imdb_id",
        "query_by_weights": "4,2,2,2,4",
        "sort_by": "sort_by_date:desc",
        "limit": str(limit),
        "page": "1",
        "highlight_fields": "none",
        "use_cache": "true",
        "analytics_tag": "2026-12-13",
    }
    r = http.get(SEARCH_API, params=params, impersonate="chrome", timeout=30,
                 headers={"User-Agent": UA, "Origin": host, "Referer": host + "/"})
    if r.status_code != 200:
        raise RuntimeError(f"search proxy HTTP {r.status_code}: {r.text[:200]}")
    out = []
    for hit in r.json().get("hits", []):
        d = hit.get("document", {})
        permalink = d.get("permalink") or ""
        if not permalink:
            continue
        out.append({
            "title": clean_text(d.get("post_title", "")),
            "url": host + permalink,
            "imdb_id": d.get("imdb_id") or "",
            "date": d.get("post_date") or "",
        })
    return out


def score(q: str, title: str) -> float:
    """Cheap relevance: token coverage with a year-agreement bonus."""
    qn, tn = q.lower(), title.lower()
    qtok = set(re.findall(r"[a-z0-9]+", qn))
    ttok = set(re.findall(r"[a-z0-9]+", tn))
    if not qtok:
        return 0.0
    cov = len(qtok & ttok) / len(qtok)
    qy = re.search(r"\b(19|20)\d{2}\b", qn)
    ty = re.search(r"\b(19|20)\d{2}\b", tn)
    if qy and ty:
        cov += 0.1 if qy.group(0) == ty.group(0) else -0.3
    return round(min(1.0, cov), 3)


# ----------------------------------------------------------------- resolve
def resolve(query: str, quality: str | None = None, *, do_verify: bool = True,
            verbose: bool = False) -> dict:
    """query -> best matching film -> download options -> signed URLs (+ verify)."""
    cands = search(query)
    if not cands:
        return {"error": "no search hits", "query": query}
    for c in cands:
        c["score"] = score(query, c["title"])
    cands.sort(key=lambda c: c["score"], reverse=True)

    best = cands[0]
    client = HDHub4u(output_dir=os.path.join(ROOT, "downloads"), verbose=verbose)
    title, options = client.parse_movie_page(best["url"])
    if not options:
        return {"error": "no download options on page", "page": best["url"],
                "matches": cands[:5]}

    if quality:
        want = quality_res(quality)
        options = [o for o in options if quality_res(o["label"]) == want] or options

    cache: dict = {}
    rows = []
    for opt in options:
        method, links = client.resolve_option(title, opt, cache)
        row = {"label": opt["label"], "server": opt["server"],
               "size_bytes": parse_size_label(opt["label"]),
               "via": method or "failed", "links": links}
        if links:
            row["best"] = pick_best(links)
        if do_verify and row.get("best"):
            v = byteverify(row["best"]["url"],
                           headers={"Referer": "https://new18.hdhub4u.cl/"})
            row["verified"] = {k: v[k] for k in
                               ("ok", "status", "container", "magic_hex",
                                "bytes_read", "total_size", "speed_mib_s", "note")}
        rows.append(row)

    rows.sort(key=lambda r: quality_res(r["label"]) or "0", reverse=True)
    return {"query": query, "page": best["url"], "title": normalize_title(title),
            "match_score": best["score"], "options": rows,
            "matches": cands[:5]}


# --------------------------------------------------------------------- cli
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="HDHub4u headless source")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--json", action="store_true", dest="as_json")

    p = sub.add_parser("resolve")
    p.add_argument("query")
    p.add_argument("-q", "--quality", help="4K/2160p, 1080p, 720p, 480p")
    p.add_argument("--no-verify", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")

    p = sub.add_parser("verify")
    p.add_argument("url")
    p.add_argument("--referer")

    a = ap.parse_args(argv)

    if a.cmd == "search":
        rows = search(a.query)
        if a.as_json:
            print(json.dumps(rows, indent=2, ensure_ascii=False))
        else:
            for r in rows:
                print(f"  {score(a.query, r['title']):.2f}  {r['title'][:100]}\n        {r['url']}")
        return 0

    if a.cmd == "resolve":
        res = resolve(a.query, a.quality, do_verify=not a.no_verify,
                      verbose=a.verbose)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if any(o.get("best") for o in res.get("options", [])) else 1

    v = byteverify(a.url, headers={"Referer": a.referer} if a.referer else {})
    print(json.dumps(v, indent=2))
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
