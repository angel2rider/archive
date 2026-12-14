#!/usr/bin/env python3
"""MoviesMod (moviesmod.free) -> direct HTTPS file URL, headless.

MoviesMod is the *same gate family* as UHDMovies, with one extra publishing hop.
Chain proven 2026-12-13:

    # catalogue (search is behind a CF managed challenge - the sitemap is not)
    GET  https://moviesmod.free/sitemap.xml                      200  index of post-sitemap..post-sitemap22
    GET  https://moviesmod.free/post-sitemap.xml                 200  1001 newest posts (reverse-chron)

    # film
    GET  https://moviesmod.free/download-<slug>/                  200  156 KB
         -> "Download Links"  href https://links.modpro.blog/archives/<id>
         (TV/season pages short-circuit to https://episodes.modpro.blog/archives/<id>,
          which carries the same `?sid=` buttons per episode + a "All Episodes Batch")

    # intermediate publisher
    GET  https://links.modpro.blog/archives/<id>                  200
         -> 🚀 Google Drive (Server 2) -> https://en.thenaukriadda.in/?sid=<b64>
         -> ⚡ G-Direct               -> https://gdrivepro.xyz/r.php?id=<b64>   (not needed)
         -> ⬇️ OneDrive               -> another ?sid=
         -> 📌 Other Download Links   -> https://urlflix.xyz/gets/<id>          (not needed)

    # the UHDMovies gate (scripts/uhdmovies.py, unchanged)
    GET  en.thenaukriadda.in/?sid=…                              200  _lp_http form
    POST en.thenaukriadda.in/                                    200  _lp_http2/_lp_token/_lp_chain/_lp_hop_index
    POST en.thenaukriadda.in/<article-slug>/                     200  JS-set cookie + ?lp_go=lp-<id>
    GET  ?lp_go=lp-<id>                                          200  location.replace('driveseed…')
    GET  driveseed.org/r|/l?…                                    200  -> /file/<fid> (movies) or /list/<id> (packs)
    GET  driveseed.org/file/<fid>                                200  Cloud/Instant Download button
    GET  cdn.video-gen.xyz/…::<sig>                              302  -> video-seed.dev/?url=<google>
    GET  video-downloads.googleusercontent.com/<blob>            200  video/mkv

Reused verbatim: `scripts/uhdmovies.py` (`gate`, `resolve`, `files`, `verify`).
Nothing about the gate was re-implemented here - only the MoviesMod-specific
front half (sitemap search + modpro hop) is new.

Gotchas
-------
* `?s=` and `/wp-json/` on moviesmod.free answer **403 Cloudflare managed challenge**
  (`cf-mitigated: challenge`, "Just a moment...") at every impersonation profile.
  `sitemap.xml` is served from cache and is **200** - that is the catalogue.
* `?sid=` is one-shot: fetch the modpro page again for every resolve.
* Season pages land on `driveseed.org/list/<id>` (a directory of episodes), not a
  single file - `files()` there needs the per-episode rows; movies land on `/file/<fid>`.

CLI::

    python scripts/site_moviesmod.py --search "Someones Gaze"
    python scripts/site_moviesmod.py --files "<film url>"
    python scripts/site_moviesmod.py --query "Someones Gaze" --verify
"""

from __future__ import annotations

import argparse
import html as htmllib
import json
import re
import sys
import urllib.parse

from curl_cffi import requests as cffi

BASE = "https://moviesmod.free"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
MODPRO = re.compile(r"https://(?:links|episodes)\.modpro\.blog/archives/\d+")
SID_RE = re.compile(r"https://en\.thenaukriadda\.in/\?sid=[^\"'<\s]+")


def _get(url: str, referer: str | None = None, timeout: int = 45):
    h = {"User-Agent": UA}
    if referer:
        h["Referer"] = referer
    r = cffi.get(url, headers=h, impersonate="chrome", timeout=timeout,
                 allow_redirects=True)
    if r.status_code >= 400:
        raise RuntimeError(f"GET {url} -> {r.status_code}")
    return r


# --------------------------------------------------------------------------- catalogue

_CATALOGUE: list[str] | None = None


def catalogue(refresh: bool = False) -> list[str]:
    """All post URLs from the Yoast sitemap index (newest first in sitemap 1)."""
    global _CATALOGUE
    if _CATALOGUE is not None and not refresh:
        return _CATALOGUE
    urls: list[str] = []
    idx = _get(f"{BASE}/sitemap.xml").text
    for sm in re.findall(r"<loc>(https://[^<]*post-sitemap\d*\.xml)</loc>", idx):
        try:
            txt = _get(sm).text
        except Exception:
            continue
        urls += [u for u in re.findall(r"<loc>([^<]+)</loc>", txt) if u.rstrip("/") != BASE]
    _CATALOGUE = urls
    return urls


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def search(query: str, limit: int = 10) -> list[dict]:
    """Sitemap-backed search (the HTML/REST search is CF-challenged)."""
    q = _norm(query)
    toks = [t for t in q.split() if len(t) > 1]
    scored: list[tuple[int, str]] = []
    for u in catalogue():
        slug = _norm(urllib.parse.urlsplit(u).path.replace("/download-", "/"))
        if not all(t in slug for t in toks):
            continue
        score = sum(len(t) for t in toks if t in slug) - abs(len(slug) - len(q)) // 8
        scored.append((score, u))
    scored.sort(key=lambda x: -x[0])
    return [{"title": p.rsplit("/", 1)[-1].replace("-", " "), "url": p}
            for _, p in scored[:limit]]


def movie_url(query: str) -> str:
    hits = search(query, 5)
    if not hits:
        raise RuntimeError(f"no MoviesMod result for {query!r}")
    return hits[0]["url"]


# --------------------------------------------------------------------------- film page

def files(film_url: str) -> list[dict]:
    """The three publisher buttons on a MoviesMod film page."""
    page = _get(film_url).text
    out, seen = [], set()
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page, re.S | re.I):
        hm = re.search(r'href="([^"]+)"', m.group(1))
        if not hm:
            continue
        href = htmllib.unescape(hm.group(1))
        if not MODPRO.match(href) or href in seen:
            continue
        seen.add(href)
        label = re.sub(r"\s+", " ",
                       htmllib.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        out.append({"label": label or "Download Links", "url": href})
    return out


def sids(modpro_url: str) -> list[str]:
    """Fresh `?sid=` links off a links.modpro.blog page (one-shot, fetch every time)."""
    page = _get(modpro_url, referer=BASE).text
    return [htmllib.unescape(s) for s in SID_RE.findall(page)]


# --------------------------------------------------------------------------- resolve

def resolve(film_url: str, *, index: int = 0) -> dict:
    sys.path.insert(0, __file__.rsplit("/", 1)[0])
    import uhdmovies

    hops = files(film_url)
    if not hops:
        return {"ok": False, "error": "no modpro button on film page", "film": film_url}
    errs = []
    for hop in hops:
        try:
            for sid in sids(hop["url"]):
                try:
                    r = uhdmovies.resolve(sid)
                    return {"ok": True, "film": film_url, "publisher": hop["label"],
                            "modpro": hop["url"], "direct_url": r["direct_url"],
                            "filename": r["filename"], "size": r["size"],
                            "kind": r["kind"], "page": r["page"],
                            "chain": r["chain"]}
                except Exception as e:
                    errs.append(f"{hop['url']}: {e}")
                    break  # sids are one-shot; next publisher instead of replaying
        except Exception as e:
            errs.append(f"{hop['url']}: {e}")
    return {"ok": False, "film": film_url, "errors": errs[:6]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--search", metavar="QUERY")
    ap.add_argument("--catalogue", action="store_true", help="count/enumerate posts")
    ap.add_argument("--files", metavar="FILM_URL")
    ap.add_argument("--resolve", metavar="MODPRO_URL")
    ap.add_argument("--query", metavar="QUERY")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--cap-mib", type=float, default=3.0)
    a = ap.parse_args(argv)

    if a.catalogue:
        c = catalogue(refresh=True)
        print(json.dumps({"posts": len(c), "first": c[:3], "last": c[-2:]}, indent=2))
        return 0
    if a.search:
        print(json.dumps(search(a.search), indent=2, ensure_ascii=False))
        return 0
    if a.files:
        print(json.dumps(files(a.files), indent=2, ensure_ascii=False))
        return 0
    if a.resolve:
        print(json.dumps(sids(a.resolve), indent=2)[:2000])
        return 0
    if a.query:
        res = resolve(movie_url(a.query))
        if a.verify and res.get("ok"):
            import sweep_verify
            res["verify"] = sweep_verify.verify(res["direct_url"], a.cap_mib,
                                               referer="https://video-seed.dev/")
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str)[:4000])
        return 0 if res.get("ok") else 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
