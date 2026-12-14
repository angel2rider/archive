#!/usr/bin/env python3
"""MoviesDrive (new6.moviesdrive.cyou) -> signed HTTPS file URL. No browser.

Chain proven 2026-12-13:

    GET  /wp-json/wp/v2/search?search=<q>                      200  JSON (film pages)
    GET  /<slug>/                                              200  film page
         -> quality buttons href  https://mdrive.lol/archive/<id>/       (one per quality)
    GET  https://mdrive.lol/archive/<id>/                      200  archive page (WordPress)
         -> <a href="https://hubcloud.mov/drive/<hid>">        (plain HTML, no cipher)
         -> (sometimes) https://gdflix.vip/file/<fid>
    GET  https://hubcloud.mov/drive/<hid>                      200
         -> https://gamerxyt.com/hubcloud.php?host=hubcloud&id=<hid>&token=<b64>
    GET  <that>                                                200
         -> pre-signed AWS SigV4 r2 URL, X-Amz-Expires=28800
    GET  <r2 URL>  Range: bytes=0-3145727                       206/200  Matroska

Yields: `scripts/hubcloud.py` (signed-URL walker) and `scripts/gdflix.py`.

Notes
-----
* mdrive.lol is the per-quality archive mirror; it also exposes
  `/wp-json/wp/v2/posts?per_page=100&page=N` for bulk enumeration.
* WordPress search works on this domain (moviesmod.free's `?s=` and `/wp-json/`
  are behind a Cloudflare managed challenge; here they are open).
* old mdrive archive pages carry *expired* hubcloud tokens ("Token Expired") and
  dead gdflix URLs (HTTP 400 from googleusercontent) - always resolve, never trust.
* No torrents, no login, no captcha.

CLI::

    python scripts/site_moviesdrive.py --search "Proxies 2026"
    python scripts/site_moviesdrive.py --files "<film url>"
    python scripts/site_moviesdrive.py --query "Proxies 2026" --verify
"""

from __future__ import annotations

import argparse
import html as htmllib
import json
import re
import sys
import urllib.parse

from curl_cffi import requests as cffi

BASE = "https://new6.moviesdrive.cyou"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
SIZE_LINE = re.compile(r"\[\s*([\d.]+\s*[KMG]B)\s*\]", re.I)


def _get(url: str, **kw):
    r = cffi.get(url, impersonate="chrome", timeout=kw.pop("timeout", 45),
                 headers={"User-Agent": UA, **kw.pop("headers", {})}, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"GET {url} -> {r.status_code}")
    return r


# --------------------------------------------------------------------------- search

def search(query: str, limit: int = 10) -> list[dict]:
    """WordPress REST search -> [{"title","url"}]."""
    url = f"{BASE}/wp-json/wp/v2/search?per_page={limit}&search=" + urllib.parse.quote(query)
    try:
        hits = _get(url).json()
    except Exception as e:
        raise RuntimeError(f"wp-json search failed: {e}") from e
    return [{"title": htmllib.unescape(h.get("title", "")), "url": h["url"]} for h in hits]


def movie_url(query: str) -> str:
    hits = search(query, 5)
    if not hits:
        raise RuntimeError(f"no MoviesDrive result for {query!r}")
    return hits[0]["url"]


# --------------------------------------------------------------------------- film page

def files(film_url: str) -> list[dict]:
    """Quality buttons on a film page -> mdrive archive pages."""
    page = _get(film_url).text
    out, seen = [], set()
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page, re.S | re.I):
        href = re.search(r'href="([^"]+)"', m.group(1))
        if not href:
            continue
        h = htmllib.unescape(href.group(1))
        if "mdrive.lol/archive/" not in h or h in seen:
            continue
        seen.add(h)
        label = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        size = SIZE_LINE.search(label)
        out.append({"quality": label.split("[")[0].strip() or "?",
                    "size": size.group(1) if size else "",
                    "archive": h})
    return out


def archive_links(archive_url: str) -> dict:
    """hubcloud / gdflix ids published by one mdrive archive page."""
    page = _get(archive_url, headers={"Referer": BASE}).text
    return {
        "hubcloud": sorted(set(re.findall(r"https://hubcloud\.[a-z]+/drive/[A-Za-z0-9]+", page))),
        "gdflix": sorted(set(re.findall(r"https://gdflix\.[a-z]+/file/[A-Za-z0-9]+", page))),
        "hubdrive": sorted(set(re.findall(r"https://hubdrive\.[a-z]+/file/[A-Za-z0-9]+", page))),
    }


# --------------------------------------------------------------------------- resolve

def resolve(archive_url: str, *, index: int = 0) -> dict:
    """mdrive archive -> hubcloud (preferred) or gdflix -> direct URL."""
    sys.path.insert(0, __file__.rsplit("/", 1)[0])
    import gdflix
    import hubcloud

    links = archive_links(archive_url)
    errors = []
    for u in links["hubcloud"][index:] + links["hubdrive"]:
        try:
            r = hubcloud.resolve(u)
            return {"ok": True, "via": "hubcloud", "archive": archive_url,
                    "direct_url": r.direct_url, "filename": r.filename,
                    "size_bytes": r.size, "notes": r.notes}
        except Exception as e:
            errors.append(f"hubcloud {u}: {e}")
    for u in links["gdflix"][index:]:
        try:
            r = gdflix.resolve(u)
            return {"ok": True, "via": "gdflix", "archive": archive_url,
                    "direct_url": r["direct_url"], "host": r["host"]}
        except Exception as e:
            errors.append(f"gdflix {u}: {e}")
    return {"ok": False, "archive": archive_url, "links": links, "errors": errors}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--search", metavar="QUERY")
    ap.add_argument("--files", metavar="FILM_URL")
    ap.add_argument("--resolve", metavar="ARCHIVE_URL")
    ap.add_argument("--query", metavar="QUERY")
    ap.add_argument("--pick", type=int, default=0)
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--cap-mib", type=float, default=3.0)
    a = ap.parse_args(argv)

    if a.search:
        print(json.dumps(search(a.search), indent=2, ensure_ascii=False))
        return 0
    if a.files:
        print(json.dumps(files(a.files), indent=2, ensure_ascii=False))
        return 0
    if a.resolve:
        print(json.dumps(resolve(a.resolve, index=a.pick), indent=2, ensure_ascii=False))
        return 0
    if a.query:
        film = movie_url(a.query)
        fs = files(film)
        if not fs:
            print(json.dumps({"ok": False, "error": "no quality buttons", "film": film}))
            return 1
        pick = fs[min(a.pick, len(fs) - 1)]
        res = resolve(pick["archive"])
        res["film"] = film
        res["quality"] = pick["quality"]
        if a.verify and res.get("ok"):
            import sweep_verify
            res["verify"] = sweep_verify.verify(res["direct_url"], a.cap_mib,
                                                referer="https://hubcloud.mov/")
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
        return 0 if res.get("ok") else 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
