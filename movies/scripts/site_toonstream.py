#!/usr/bin/env python3
"""site_toonstream.py - ToonStream (toonstream.us) headless source.

Anime/cartoon streaming site. Everything needed is plain HTTP:

  * JSON search             `GET /search/all?q=<q>` -> {"count","data":[{"title","type","url"}]}
  * catalogue               `/series/<slug>` (episode list), `/movies/<slug>`
  * a 24-hour access gate   (see below) - bypassed with ONE POST, no browser
  * download hub            each episode/movie page links 4 mirrors:
        rubystm.com/d/<id>.html          (Streamtape clone; JS-only -> not used)
        filesforever.link/file/<id>      (this is the one that works)
        vidmoly.me/dl/<id>               (Cloudflare "Just a moment" -> NO_BROWSER_PATH)
        download.openx.xyz/?v=<id>       (JS loader)

The gate is the interesting part.  Episodes answer a "24-Hour Access Redirect System"
page that *looks* browser-only ("Pick a shortener to solve", "skip ad once or twice").
It is not: the page's `continueWithAds()` handler just waits 3 s in a `setInterval`
and then POSTs a JSON body.  The 3 s is client-side only, and the endpoint takes
nothing but `returnTo`::

    POST https://toonstream.us/api/access/ads/verify   {"returnTo":"/episode/<...>/"}
    200 {"success":true,"active":true,"message":"24-hour access activated!",
         "expiresAt":"2026-12-13T06:43:00.583Z"}
    Set-Cookie: access_device=<uuid>; access_token=<64 hex>

After that the same URL renders the real page (16 KB gate -> 140 KB player page).

Then the direct file is *literal text* in the download page::

    GET https://filesforever.link/file/<id>        -> 302 pro.theneozen.com/files/<id>
        200 page contains:
        const fileurl = "https://icy-feather-*.jakcminasi.workers.dev/?id=<token>&name=<file>";
        const filename = "[Toonhub4u] One Punch Man S01E01 480p x264 BluRay … .mkv";

Usage::

    python scripts/site_toonstream.py search "one punch man"
    python scripts/site_toonstream.py episodes /series/one-punch-man
    python scripts/site_toonstream.py resolve /episode/one-punch-man-1x1/
    python scripts/site_toonstream.py resolve "one punch man" --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.parse import quote, urljoin

from curl_cffi import requests as http

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from byteverify import verify as byteverify          # noqa: E402

BASE = "https://toonstream.us"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
RES_RE = re.compile(r"\b(2160p|1080p|720p|480p|360p)\b", re.I)
FILEURL_RE = re.compile(r'const\s+fileurl\s*=\s*"([^"]+)"')
FILENAME_RE = re.compile(r'const\s+filename\s*=\s*"([^"]+)"')
EPISODE_RE = re.compile(r'href="(/episode/[^"]+)"')
GATE_MARK = "24-Hour Access"


def new_session() -> http.Session:
    s = http.Session(impersonate="chrome")
    s.headers.update({"User-Agent": UA})
    return s


# ------------------------------------------------------------------ search
def search(query: str, kind: str | None = None, session=None) -> list[dict]:
    """`/search/all` JSON. kind: 'series' | 'movie' | None."""
    s = session or new_session()
    r = s.get(f"{BASE}/search/all", params={"q": query}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"search HTTP {r.status_code}: {r.text[:160]}")
    data = r.json().get("data") or []
    out = [{"title": d.get("title", ""), "type": d.get("type", ""),
            "url": urljoin(BASE, d.get("url", ""))} for d in data]
    if kind:
        out = [x for x in out if x["type"] == kind]
    return out


def score(query: str, title: str) -> float:
    qtok = set(re.findall(r"[a-z0-9]+", query.lower()))
    ttok = set(re.findall(r"[a-z0-9]+", title.lower()))
    if not qtok:
        return 0.0
    return round(min(1.0, len(qtok & ttok) / len(qtok)), 3)


# --------------------------------------------------------------- unlock
def unlock(session=None) -> dict:
    """Activate the 24-hour pass. One POST; the 3 s 'ad' wait is client-side only."""
    s = session or new_session()
    s.get(BASE + "/", timeout=25)                     # get the device cookie
    r = s.post(f"{BASE}/api/access/ads/verify",
               json={"returnTo": "/"},
               headers={"Content-Type": "application/json", "Origin": BASE,
                        "Referer": BASE + "/"},
               timeout=30)
    try:
        body = r.json()
    except Exception:                                 # noqa: BLE001
        body = {"raw": r.text[:160]}
    body["status"] = r.status_code
    return body


def is_gated(html: str) -> bool:
    return GATE_MARK in html or "/api/access/ads/verify" in html and "download-btn" not in html


def get_page(path_or_url: str, session=None, *, auto_unlock: bool = True) -> tuple[str, str]:
    """Fetch a page, transparently unlocking the 24 h gate once. -> (html, final_url)"""
    s = session or new_session()
    url = urljoin(BASE, path_or_url)
    r = s.get(url, timeout=30)
    if r.status_code == 200 and is_gated(r.text):
        if auto_unlock:
            unlock(s)
            r = s.get(url, timeout=30)
    return r.text, str(r.url)


def episodes(series_path: str, session=None) -> list[dict]:
    """series page -> [{url, label}]"""
    html, _ = get_page(series_path, session)
    eps = list(dict.fromkeys(urljoin(BASE, h) for h in EPISODE_RE.findall(html)))
    return [{"url": u, "label": u.rstrip("/").rsplit("/", 1)[-1]} for u in eps]


# --------------------------------------------------------------- resolve
def download_links(page_html: str) -> list[dict]:
    """Every anchor on a page whose text is 'Download' and which points off-site."""
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', page_html, re.S):
        href, label = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
        if not re.search(r"\bdownload\b", label, re.I) or href in seen:
            continue
        seen.add(href)
        host = href.split("/")[2]
        out.append({"url": href, "host": host,
                    "kind": ("filesforever" if "filesforever" in host else
                             "streamtape" if "rubystm" in host or "nuvorel" in host else
                             "vidmoly" if "vidmoly" in host else
                             "openx" if "openx" in host else "other")})
    return out


def resolve_filesforever(page_url: str, session=None) -> dict:
    """filesforever /file/<id> -> theneozen page -> const fileurl"""
    s = session or new_session()
    r = s.get(page_url, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"filesforever HTTP {r.status_code}")
    m = FILEURL_RE.search(r.text)
    if not m:
        raise RuntimeError("no `const fileurl` on download page")
    url = m.group(1).replace("\\/", "/")
    fname = FILENAME_RE.search(r.text)
    return {"direct_url": url, "filename": fname.group(1) if fname else "",
            "via": "filesforever->theneozen", "page": str(r.url)}


def resolve(target: str, *, do_verify: bool = True, quality: str | None = None) -> dict:
    """episode/movie path (or a search query) -> direct file URL(s)."""
    s = new_session()
    matches = []
    path = target

    if not target.startswith("/"):
        matches = search(target, session=s)
        if not matches:
            return {"error": "no search hits", "query": target}
        for m in matches:
            m["score"] = score(target, m["title"])
        matches.sort(key=lambda m: m["score"], reverse=True)
        best = matches[0]
        if best["type"] == "series":
            eps = episodes(best["url"], s)
            if not eps:
                return {"error": "series has no episodes", "series": best["url"],
                        "matches": matches[:5]}
            path = eps[0]["url"]
        else:
            path = best["url"]

    html, final = get_page(path, s)
    gated = is_gated(html)

    links = download_links(html)
    if quality:
        q = quality.lower().rstrip("p") if quality.lower() not in ("4k", "2160p") else "2160"
        cand = [l for l in links if True]   # quality lives in the filename, filtered later
        links = cand or links

    rows = []
    for l in links:
        row = dict(l, direct_url=None, filename="", verified=None, error=None)
        if l["kind"] == "filesforever":
            try:
                res = resolve_filesforever(l["url"], s)
                row.update(direct_url=res["direct_url"], filename=res["filename"],
                           via=res["via"])
                if do_verify:
                    v = byteverify(res["direct_url"],
                                   headers={"Referer": "https://pro.theneozen.com/"})
                    row["verified"] = {k: v[k] for k in
                                       ("ok", "status", "container", "magic_hex",
                                        "bytes_read", "total_size", "content_type",
                                        "speed_mib_s", "note")}
            except Exception as e:                    # noqa: BLE001
                row["error"] = f"filesforever: {e}"[:180]
        elif l["kind"] == "vidmoly":
            row["error"] = 'NO_BROWSER_PATH: host serves Cloudflare "Just a moment..." (403)'
        elif l["kind"] == "streamtape":
            row["error"] = "no static videolink on /d/ page (JS-only player)"
        else:
            row["error"] = "not attempted (JS loader)"
        rows.append(row)

    good = [r for r in rows if r.get("direct_url")]
    if quality and good:
        want = quality.lower()
        f = [r for r in good if want.rstrip("p") in (r.get("filename") or "").lower()]
        good = f or good

    return {"query": target, "page": final, "gated": gated, "matches": matches[:5],
            "downloads": rows, "best": good[0] if good else None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ToonStream headless source")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("search"); p.add_argument("query")
    p.add_argument("--type", choices=["series", "movie"])
    p = sub.add_parser("episodes"); p.add_argument("series")
    p = sub.add_parser("unlock")
    p = sub.add_parser("resolve"); p.add_argument("target")
    p.add_argument("-q", "--quality"); p.add_argument("--no-verify", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "search":
        for m in search(a.query, a.type):
            print(f"  {score(a.query, m['title']):.2f} [{m['type']:6}] {m['title'][:70]}\n        {m['url']}")
        return 0

    if a.cmd == "episodes":
        for e in episodes(a.series):
            print(" ", e["url"])
        return 0

    if a.cmd == "unlock":
        print(json.dumps(unlock(), indent=2))
        return 0

    res = resolve(a.target, do_verify=not a.no_verify, quality=a.quality)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("best") else 1


if __name__ == "__main__":
    raise SystemExit(main())
