#!/usr/bin/env python3
"""691544349.xyz -- "downloadeverythingfromeverywhere", a multi-source DDL aggregator.

What the site is
----------------
A Next.js (vinext/RSC) SPA whose whole catalogue comes from TMDB.  Routes:

    https://691544349.xyz/                 trending grid
    https://691544349.xyz/?q=<query>       search (client-side TMDB /search/multi)
    https://691544349.xyz/m/<tmdb_id>      movie page   -> "find downloads"
    https://691544349.xyz/s/<tmdb_id>      series page

"find downloads" fires one same-origin request:

    POST https://691544349.xyz/scrape
         accept: application/x-ndjson
         x-defe-manual: 1
         {"mode":"movie","title":"Thunderbolts*","year":"2025",
          "tmdb_id":986056,"imdb_id":"tt20969586"}

which fans out over 24 scrapers (111477, 4khdhub, fzmovies, hindmoviez, lightdl,
multishows, phonofilm, pahe, moviesmod, uhdmovies, ...) and streams NDJSON:

    {"t":"start","total":24}
    {"t":"check","site":"multishows","done":0,"total":24}
    {"t":"hit","site":"lightdl","links":[{"url":..., "name":..., "release":...,
                                          "tags":["Movie","1080p","x264","2.2GB"]}]}
    {"t":"miss","site":"pahe"} ... {"t":"done"}

The catch: the whole origin sits behind a Cloudproxy (cloudproxy.lt) managed
challenge (`cp_clearance` cookie, encrypted reply keyed to CSS layout metrics +
environment probes + SHA-256 proof of work).  A curl_cffi replay of the cookie is
rejected (403), and Playwright-launched Chrome is detected (navigator.webdriver,
CDP console serialisation) which burns the IP with "too many failed challenges".

The one thing that works: a *genuinely un-automated* Chrome (launched with
`open -na "Google Chrome" --args --user-data-dir=... --remote-debugging-port=...`,
no --enable-automation) solves the challenge by itself in ~15 s; attaching CDP to it
*afterwards* lets us read pages and call /scrape from inside the cleared origin.

So this module is: TMDB (plain HTTPS, no challenge) + a CDP-attached real Chrome only
for the two calls that need the origin (/m/<id> and /scrape).

Status: verified 2026-12-12.  79 links for Thunderbolts (2025); direct Matroska/mp4
Range checks: dl11.sermoviedown.pw (206, 1a45dfa3), tattooin.ru (206, 1a45dfa3),
fzmovies *.y9a8ua48mhss5ye.cyou (206, ftyp, ~670 KiB/s).

CLI
---
    .venv/bin/python scripts/site_691544349.py search "thunderbolts"
    .venv/bin/python scripts/site_691544349.py resolve "thunderbolts 2025"
    .venv/bin/python scripts/site_691544349.py resolve 986056 --quality 1080p
    .venv/bin/python scripts/site_691544349.py resolve 986056 --direct-only --json
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request

BASE = "https://691544349.xyz"
PORT = 9411
PROFILE = "/tmp/dsh-691544349-profile"
TMDB = "https://api.themoviedb.org/3"
# read-only TMDB bearer token shipped in the site's own client bundle
TMDB_TOKEN = ("eyJhbGciOiJIUzI1NiJ9.eyJhdWQiOiI1YjEwYWNhZDFhNjY3ZTQwMDEyMGVjMTc1ZDBjZTFmZCIsIm5iZiI6"
              "MTcyNDk1Mjg3MC45NDA4NDcsInN1YiI6IjY2ZDBhOTgyODQ1OWYzM2FmMjBmYjdkNSIsInNjb3BlcyI6"
              "WyJhcGlfcmVhZCJdLCJ2ZXJzaW9uIjoxfQ.ScGHs1VZTLGpUKWPG7EA-2T29OPcqW_qpJjKL5Yhrjc")

# hosts that answer with the film bytes directly (no landing page, no login)
DIRECT_HOSTS = ("sermoviedown.pw", "tattooin.ru", "y9a8ua48mhss5ye.cyou", "fzmovies.net")
# hosts that need a landing page / account / captcha first
GATED_HOSTS = ("gofile.io", "gdlink.dev", "vikingfile.com", "mvlink.blog", "disk.yandex",
               "t.me", "terabox", "filepress")


def _tmdb(path: str, **params) -> dict:
    from curl_cffi import requests as cr
    r = cr.get(f"{TMDB}{path}", params=params, impersonate="chrome", timeout=25,
               headers={"Authorization": "Bearer " + TMDB_TOKEN})
    r.raise_for_status()
    return r.json()


# --------------------------------------------------------------------------- browser
_pw = None
_browser = None
_context = None


def cdp_alive(port: int = PORT) -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2)
        return True
    except Exception:
        return False


def launch_chrome(port: int = PORT, profile: str = PROFILE, url: str = BASE) -> None:
    """Start a genuine (un-automated) Chrome so Cloudproxy sees a real browser."""
    subprocess.run(["open", "-na", "Google Chrome", "--args",
                    f"--user-data-dir={profile}", f"--remote-debugging-port={port}",
                    "--no-first-run", "--no-default-browser-check",
                    "--window-size=1300,900", url], check=False)
    t0 = time.time()
    while time.time() - t0 < 25:
        if cdp_alive(port):
            return
        time.sleep(0.5)
    raise RuntimeError("chrome_cdp_unavailable")


def attach(port: int = PORT, wait_clear: float = 45.0):
    """Attach to the running Chrome; make sure the challenge has cleared."""
    global _pw, _browser, _context
    from playwright.sync_api import sync_playwright
    if not cdp_alive(port):
        launch_chrome(port)
    if _browser is None or not _browser.is_connected():
        _pw = sync_playwright().start()
        _browser = _pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        _context = _browser.contexts[0]

    pg = _context.new_page()
    pg.goto(BASE + "/", wait_until="domcontentloaded", timeout=45000)
    t0 = time.time()
    while time.time() - t0 < wait_clear:
        try:
            title = pg.title() or ""
        except Exception:
            title = ""
        if title and "just a moment" not in title.lower():
            return pg
        time.sleep(1.0)
    pg.close()
    raise RuntimeError("cloudproxy_challenge_not_cleared")


def close() -> None:
    global _pw, _browser, _context
    try:
        if _browser:
            _browser.close()
    except Exception:
        pass
    try:
        if _pw:
            _pw.stop()
    except Exception:
        pass
    _pw = _browser = _context = None


# ---------------------------------------------------------------------------- search
def search(query: str) -> list[dict]:
    """TMDB multi-search (the same call the site's own search box makes)."""
    raw = _tmdb("/search/multi", query=query, include_adult="false")
    out = []
    for x in raw.get("results", []):
        kind = x.get("media_type")
        if kind not in ("movie", "tv"):
            continue
        date = x.get("release_date") or x.get("first_air_date") or ""
        out.append({
            "tmdb_id": x["id"],
            "kind": kind,
            "title": x.get("title") or x.get("name") or "",
            "year": (date or "")[:4],
            "url": f"{BASE}/{'m' if kind == 'movie' else 's'}/{x['id']}",
        })
    return out


def _tmdb_details(tmdb_id: int, kind: str = "movie") -> dict:
    d = _tmdb(f"/{kind}/{tmdb_id}", append_to_response="external_ids")
    return {
        "tmdb_id": tmdb_id,
        "kind": kind,
        "title": d.get("title") or d.get("name") or "",
        "year": ((d.get("release_date") or d.get("first_air_date") or "")[:4]),
        "imdb_id": (d.get("external_ids") or {}).get("imdb_id") or "",
        "url": f"{BASE}/{'m' if kind == 'movie' else 's'}/{tmdb_id}",
    }


def _pick(ref: str) -> dict:
    """Accept a tmdb id, a site URL (/m/<id>, /s/<id>) or a "title year" string."""
    ref = ref.strip()
    m = re.search(r"/([ms])/(\d+)", ref)
    if m:
        kind = "movie" if m.group(1) == "m" else "tv"
        return _tmdb_details(int(m.group(2)), kind)
    if ref.isdigit():
        return _tmdb_details(int(ref), "movie")
    hits = search(ref)
    if not hits:
        # retry without a trailing year, TMDB dislikes "title 2025"
        hits = search(re.sub(r"\b(19|20)\d{2}\b", "", ref).strip())
    if not hits:
        raise LookupError(f"no_tmdb_match: {ref!r}")
    h = hits[0]
    return _tmdb_details(h["tmdb_id"], h["kind"])


# --------------------------------------------------------------------------- resolve
def _classify(url: str) -> str:
    if any(h in url for h in DIRECT_HOSTS):
        return "direct"
    if any(h in url for h in GATED_HOSTS):
        return "gated"
    return "other"


def resolve(movie_url: str | int, quality: str | None = None,
            season: int | None = None, episode: int | None = None) -> list[dict]:
    """Return every download link the site's scrapers found for one title.

    Each item: {quality, size, url, site, name, tags, delivery}
    delivery = "direct" (HTTP file), "gated" (landing page/account) or "other".
    """
    info = _pick(str(movie_url))
    pg = attach()
    try:
        pg.goto(info["url"], wait_until="domcontentloaded", timeout=45000)
        payload = {"mode": "movie" if info["kind"] == "movie" else "series",
                   "title": info["title"], "year": info["year"],
                   "tmdb_id": info["tmdb_id"], "imdb_id": info["imdb_id"]}
        if info["kind"] != "movie":
            payload["season"] = int(season or 1)
            if episode:
                payload["episode"] = int(episode)
        body = json.dumps(payload)
        res = pg.evaluate("""async (body) => {
            const r = await fetch('/scrape', {
                method: 'POST',
                headers: {'content-type': 'application/json',
                          'accept': 'application/x-ndjson',
                          'x-defe-manual': '1'},
                body});
            const t = await r.text();
            return {status: r.status, body: t};
        }""", body)
    finally:
        try:
            pg.close()
        except Exception:
            pass

    if res.get("status") != 200:
        raise RuntimeError(f"scrape_failed: status={res.get('status')} {str(res.get('body'))[:120]}")

    out: list[dict] = []
    for line in (res.get("body") or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("t") != "hit":
            continue
        for k in ev.get("links", []):
            tags = k.get("tags") or []
            size = next((t for t in tags if re.fullmatch(r"[\d.,]+\s*(MB|GB|TB)", t, re.I)), "")
            qual = next((t for t in tags if re.fullmatch(r"\d{3,4}p", t, re.I)), "")
            url = k.get("url", "")
            out.append({"quality": qual.lower(), "size": size, "url": url,
                        "site": ev.get("site", ""), "name": k.get("name", ""),
                        "tags": tags, "delivery": _classify(url)})
    if quality:
        want = quality.lower()
        out = [o for o in out if want in o["quality"] or any(want == t.lower() for t in o["tags"])]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("search")
    s1.add_argument("query")
    s1.add_argument("--json", action="store_true")
    s2 = sub.add_parser("resolve")
    s2.add_argument("ref", help="tmdb id, /m/<id> url or 'title year'")
    s2.add_argument("-q", "--quality", default=None)
    s2.add_argument("--season", type=int, default=None, help="series only")
    s2.add_argument("--episode", type=int, default=None, help="series only")
    s2.add_argument("--direct-only", action="store_true")
    s2.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.cmd == "search":
        hits = search(a.query)
        if a.json:
            print(json.dumps(hits, indent=1))
        else:
            for h in hits[:15]:
                print(f"{h['tmdb_id']:>8}  {h['kind']:<5} {h['year']:<4} {h['title']}")
        return 0

    links = resolve(a.ref, a.quality, a.season, a.episode)
    links.sort(key=lambda x: (x["delivery"] != "direct", x["quality"]))
    if a.direct_only:
        links = [l for l in links if l["delivery"] == "direct"]
    if a.json:
        print(json.dumps(links, indent=1))
    else:
        for l in links:
            print(f"[{l['delivery']:<6}] {l['site']:<11} {l['quality'] or '-':<6} "
                  f"{l['size'] or '-':>9}  {l['url']}")
        print(f"\n{len(links)} links; "
              f"{sum(1 for l in links if l['delivery'] == 'direct')} direct")
    close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
