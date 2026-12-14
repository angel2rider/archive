#!/usr/bin/env python3
"""Cheap breadth probe: for each domain, try the standard entrypoints in parallel.

No browser. Reports status code, size, and a sniff of what the body looks like
so we can classify a site before spending time on its chain.
"""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from curl_cffi import requests as http

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

SITES = {
    "hdhub4u": "https://new18.hdhub4u.cl",
    "skymovies": "https://new6.skymovieshd.clinic",
    "zinkmovies": "https://new6.zinkmovies.mobi",
    "toonstream": "https://toonstream.us",
    "animedao": "https://anidao.to",
    "mlsbd": "https://mlsbd.co",
}

PATHS = ["/", "/wp-json/", "/wp-json/wp/v2/posts?per_page=1",
         "/sitemap.xml", "/?s=avatar", "/robots.txt"]


def probe(host, path):
    url = host + path
    out = {"url": url}
    try:
        r = http.get(url, impersonate="chrome", timeout=25, allow_redirects=True,
                     headers={"User-Agent": UA})
        out["status"] = r.status_code
        out["final"] = str(r.url)
        out["bytes"] = len(r.content)
        out["ctype"] = r.headers.get("content-type", "")
        body = r.text[:200000] if r.text else ""
        out["head"] = re.sub(r"\s+", " ", body[:160])
        low = body.lower()
        out["wp"] = "wp-content" in low or "wp-json" in low
        out["cf_challenge"] = ("just a moment" in low or "cf-chl" in low
                               or "checking your browser" in low
                               or "challenge-platform" in low)
        out["title"] = (re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
                        or [None, ""])[1][:120] if "<title" in low else ""
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"[:200]
    return out


def main():
    jobs = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        for name, host in SITES.items():
            for p in PATHS:
                jobs.append((name, pool.submit(probe, host, p)))
        res = {}
        for name, fut in jobs:
            res.setdefault(name, []).append(fut.result())

    for name, rows in res.items():
        print(f"\n=== {name}  ({SITES[name]})")
        for r in rows:
            line = f"  {r.get('status', 'ERR'):<4} {r['bytes'] if 'bytes' in r else 0:>7}B  {r['url']}"
            flags = []
            if r.get("wp"):
                flags.append("WP")
            if r.get("cf_challenge"):
                flags.append("CF-CHALLENGE")
            if r.get("final") and r["final"].rstrip("/") != r["url"].rstrip("/"):
                flags.append(f"-> {r['final'][:70]}")
            if r.get("error"):
                flags.append(r["error"])
            print(line + ("   [" + "; ".join(flags) + "]" if flags else ""))
            t = (r.get("title") or "").strip()
            if t:
                print(f"        title: {t}")
    json.dump(res, open("reports/_probe_cluster.json", "w"), indent=2)


if __name__ == "__main__":
    main()
