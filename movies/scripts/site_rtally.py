#!/usr/bin/env python3
"""Rtally (rtally.site) -> direct HTTPS file URL, headless.

Rtally is a **Sanity-backed Next.js** catalogue, not WordPress: no `/wp-json/`, no
`?s=`, and its `/sitemap.xml` only lists 94 category pages. But the *whole release
record* ships inside every `/post/<slug>` page as an escaped JSON blob, including a
backtick-delimited triple of file hosts per quality tier:

    "small":  "https://vcloud.my/<id>`https://one.vegadrive.app/s/<id>`https://filebee.live/file/<id>"
    "medium": ...   "large": ...

Chain proven 2026-12-13:

    GET  https://rtally.site/post/maarrich                       200  (162 KB, RSC payload)
         -> small/medium/large = vcloud.my ID ` vegadrive ID ` filebee ID
    GET  https://vcloud.my/3fa1nmjupyu59yw                       200  (28 KB)
         -> "Generate Download Link" is NOT an AJAX call: the URL is a *double base64
            constant* in inline JS -> atob(atob("YUhSMGNITTZMeTky..."))
            = https://vcloud.my/<id>?token=<b64>
    GET  https://vcloud.my/<id>?token=<b64>                      200  (28 KB)
         -> gpdl2.hubcloud.mov/?id=<blob>::<sig>     (302 -> <x>.workers.dev; HTML player)
         -> pixeldrain.dev/u/<pid>                   (direct)
    GET  https://pixeldrain.dev/api/file/<pid>?download          **206**
         content-range: bytes 0-3145727/3785240876, video/x-matroska, 1a45dfa3

PixelDrain is a public file host with a documented no-auth API, so this leg needs
nothing but plain HTTP. The `one.vegadrive.app` and `filebee.live` legs are *not*
usable: vegadrive's `/d/<id>/<host>` only 302s to a gated provider link, and
filebee.live redirects to filepress (excluded, see reports/SOURCES.md).

CLI::

    python scripts/site_rtally.py --search "Maarrich"
    python scripts/site_rtally.py --post https://rtally.site/post/maarrich
    python scripts/site_rtally.py --query "Maarrich" --tier large --verify
"""

from __future__ import annotations

import argparse
import base64
import html as htmllib
import json
import re
import sys
import urllib.parse

from curl_cffi import requests as cffi

BASE = "https://rtally.site"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
ATOB2 = re.compile(r"atob\(atob\('([A-Za-z0-9+/=]+)'\)\)")
PIXEL = re.compile(r"https://pixeldrain\.dev/u/([A-Za-z0-9]+)")
GP = re.compile(r"https://gpdl2\.hubcloud\.[a-z]+/\?id=[^\"'<\s]+")


def _get(url: str, referer: str | None = None, timeout: int = 45):
    h = {"User-Agent": UA}
    if referer:
        h["Referer"] = referer
    r = cffi.get(url, headers=h, impersonate="chrome", timeout=timeout,
                 allow_redirects=True)
    if r.status_code >= 400:
        raise RuntimeError(f"GET {url} -> {r.status_code}")
    return r


def slugify(title: str) -> str:
    s = title.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return re.sub(r"-{2,}", "-", s)


# --------------------------------------------------------------------------- catalogue

def post_url(query: str) -> str:
    """Rtally has no search endpoint - /post/<slug> is a direct hit test."""
    if query.startswith("http"):
        return query
    cands = [slugify(query)]
    core = re.sub(r"\b(19|20)\d{2}\b", " ", query)
    if slugify(core) not in cands:
        cands.append(slugify(core))
    for s in cands:
        try:
            r = _get(f"{BASE}/post/{s}")
            if r.status_code == 200 and "<title>" in r.text:
                return f"{BASE}/post/{s}"
        except Exception:
            continue
    raise RuntimeError(f"no rtally post for {query!r} (tried {cands})")


def search(query: str) -> list[dict]:
    try:
        u = post_url(query)
    except Exception:
        return []
    return [{"title": query, "url": u}]


# --------------------------------------------------------------------------- post page

def tiers(post: str) -> dict[str, list[str]]:
    """Backtick-delimited host triples, per quality tier."""
    page = _get(post).text
    out: dict[str, list[str]] = {}
    for tier in ("small", "medium", "large"):
        m = re.search(r'\\\\?"' + tier + r'\\\\?":\s*\\\\?"([^"\\]+)', page)
        if not m:
            continue
        out[tier] = [u for u in m.group(1).split("`") if u.startswith("http")]
    return out


# --------------------------------------------------------------------------- resolve

def vcloud_token_url(share_url: str) -> str:
    """vcloud.my ships its own download URL as atob(atob(...)) in inline JS."""
    page = _get(share_url).text
    m = ATOB2.search(page)
    if not m:
        raise RuntimeError("no atob(atob(...)) constant on vcloud page")
    inner = base64.b64decode(m.group(1)).decode()
    outer = base64.b64decode(inner).decode()
    return outer


def _pick_pixel(pids: list[str]) -> str | None:
    """The token page lists two pixeldrain ids; the first in markup is often a dead
    decoy ("PixelServer : 2").  One 1-byte Range probe tells them apart."""
    for pid in dict.fromkeys(pids):
        try:
            r = cffi.get(f"https://pixeldrain.dev/api/file/{pid}", impersonate="chrome",
                         timeout=25, headers={"Range": "bytes=0-0"}, stream=True,
                         allow_redirects=True)
            ok = r.status_code in (200, 206)
            try:
                r.close()
            except Exception:
                pass
            if ok:
                return pid
        except Exception:
            continue
    return None


def resolve(post: str, *, tier: str = "large") -> dict:
    ts = tiers(post)
    if not ts:
        return {"ok": False, "post": post, "error": "no small/medium/large fields"}
    order = [tier] + [t for t in ("large", "medium", "small") if t != tier]
    errs = []
    for t in order:
        for link in ts.get(t, []):
            try:
                if "vcloud." in link:
                    tok = vcloud_token_url(link)
                    hpage = _get(tok, referer=link).text
                    pid = _pick_pixel(PIXEL.findall(hpage))
                    if pid:
                        return {"ok": True, "post": post, "tier": t, "via": "pixeldrain",
                                "direct_url": f"https://pixeldrain.dev/api/file/{pid}?download",
                                "share_url": f"https://pixeldrain.dev/u/{pid}",
                                "vcloud": link, "token_url": tok}
                    gp = GP.findall(hpage)
                    if gp:
                        return {"ok": True, "post": post, "tier": t, "via": "hubcloud-gpdl2",
                                "direct_url": gp[0], "vcloud": link, "token_url": tok,
                                "note": "gpdl2 302s to a workers.dev player, not raw bytes"}
                    errs.append(f"{t} {link}: token page had no live pixeldrain/gpdl2 button")
                elif "vegadrive" in link:
                    errs.append(f"{t} {link}: vegadrive /d/ is gated (302 -> /s/)")
                elif "filebee" in link:
                    errs.append(f"{t} {link}: filebee -> filepress (excluded)")
            except Exception as e:
                errs.append(f"{t} {link}: {e}")
    return {"ok": False, "post": post, "tiers": ts, "errors": errs[:6]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--search", metavar="QUERY")
    ap.add_argument("--post", metavar="POST_URL")
    ap.add_argument("--query", metavar="QUERY")
    ap.add_argument("--tier", default="large")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--cap-mib", type=float, default=3.0)
    a = ap.parse_args(argv)

    if a.search:
        print(json.dumps(search(a.search), indent=2, ensure_ascii=False))
        return 0
    if a.post:
        print(json.dumps(tiers(a.post), indent=2, ensure_ascii=False)[:2500])
        return 0
    if a.query:
        res = resolve(post_url(a.query), tier=a.tier)
        if a.verify and res.get("ok"):
            import sweep_verify
            res["verify"] = sweep_verify.verify(res["direct_url"], a.cap_mib,
                                                referer=res.get("share_url"))
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str)[:3500])
        return 0 if res.get("ok") else 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
