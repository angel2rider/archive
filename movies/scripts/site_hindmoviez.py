#!/usr/bin/env python3
"""HindMoviez (live domain `v5.hindmovie.im`) -> direct HTTPS file URL, headless.

`hindmovie.vin` (the registry entry) is a **landing page only** - no catalogue, one
sitemap entry (`/`), and every call-to-action is
`https://hindmovie.vin/current.php?redirect=1` -> **302 Location: https://v5.hindmovie.im**.
That is the real site.

Chain proven 2026-12-13 (series / episodes):

    GET  https://v5.hindmovie.im/wp-json/wp/v2/search?search=<q>    200  open WP REST
    GET  https://v5.hindmovie.im/<slug>/                            200  film page
         -> "Episode List"  href https://mvlink.blog/web/<id>        (series)
         -> "Download Links" href https://links.joshapp.blog/<id>    (movies)
    GET  https://mvlink.blog/web/<id>                               200
         -> per-episode https://hshare.lol/?id=<filename>.mkv  (+ a .zip batch row)
    GET  https://hshare.lol/?id=<filename>                          200 -> /f.php?id=<b64>&key=&fs=
         -> GDShine   https://gdshine.org/s/<sid>                    (client-rendered app)
         -> GDirect   https://gdirect.online/redirect.php?id=<b64>   (302 -> index.php?id=)
         -> HPage     https://hcloud.ink/redirect.php?url=<b64(b64(url))>
    GET  https://hcloud.ink/direct/index.php?url=<b64>              200
         -> four  Server N  buttons  https://<x>.workers.dev/?file=<b64>
    GET  https://md.nuxatrequoujoi-5721.workers.dev/?file=…         **206**
         content-range: bytes 0-3145727/124342994, video/x-matroska, 1a45dfa3

So there is **no JS and no gate**: the hcloud hop is pure double-base64 and the
workers.dev hosts honour Range.

Movies are a different publisher hop (`links.joshapp.blog/<id>` -> `boldb.site/?id=<file>`
-> `gdshine.org/s/<sid>`). GDShine is a **Next.js app** whose download URL is minted
client-side: `/api/share/<sid>` and `/api/files/s/<sid>` return metadata only, and
`/api/dbk/link/<uuid>` answers `{"success":false,"error":"backup server is off"}`.
That leg is unresolved - see reports/hindmoviez.md.

CLI::

    python scripts/site_hindmoviez.py --search "Avatar Seven Havens"
    python scripts/site_hindmoviez.py --files "<film url>"
    python scripts/site_hindmoviez.py --query "Avatar Seven Havens Season 1" --verify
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

BASE = "https://v5.hindmovie.im"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
MVLINK = re.compile(r"https://(?:mvlink\.blog/(?:web|movie)/\d+|links\.joshapp\.[a-z]+/\d+)")
HSHARE = re.compile(r"https://hshare\.lol/\?id=[^\"'<\s]+")
WORKERS = re.compile(r"https://[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev/\?file=[^\"'<\s]+")


def _get(url: str, referer: str | None = None, timeout: int = 45):
    h = {"User-Agent": UA}
    if referer:
        h["Referer"] = referer
    r = cffi.get(url, headers=h, impersonate="chrome", timeout=timeout,
                 allow_redirects=True)
    if r.status_code >= 400:
        raise RuntimeError(f"GET {url} -> {r.status_code}")
    return r


def _b64(s: str, depth: int = 1) -> str:
    """Decode a url-safe-ish base64 chain until it stops looking like base64."""
    out = s
    for _ in range(depth):
        try:
            out = base64.b64decode(urllib.parse.unquote(out) + "==" * 3).decode()
        except Exception:
            break
    return out


# --------------------------------------------------------------------------- catalogue

def search(query: str, limit: int = 10) -> list[dict]:
    url = f"{BASE}/wp-json/wp/v2/search?per_page={limit}&search=" + urllib.parse.quote(query)
    hits = _get(url).json()
    return [{"title": htmllib.unescape(h.get("title", "")), "url": h["url"]} for h in hits]


def movie_url(query: str) -> str:
    hits = search(query, 5)
    if not hits:
        raise RuntimeError(f"no HindMoviez result for {query!r}")
    return hits[0]["url"]


# --------------------------------------------------------------------------- hops

def files(film_url: str) -> list[dict]:
    """Publisher buttons: Episode List (series) or Download Links (movie)."""
    page = _get(film_url).text
    out, seen = [], set()
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page, re.S | re.I):
        hm = re.search(r'href="([^"]+)"', m.group(1))
        if not hm:
            continue
        href = htmllib.unescape(hm.group(1))
        if not MVLINK.match(href) or href in seen:
            continue
        seen.add(href)
        label = re.sub(r"\s+", " ",
                       htmllib.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        out.append({"label": label or "links", "url": href})
    return out


def hshare_pages(publisher_url: str) -> list[dict]:
    """Rows on an mvlink/joshapp page -> hshare (or boldb) landing links."""
    page = _get(publisher_url).text
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        href = htmllib.unescape(m.group(1))
        if href in seen or not re.match(r"https://hshare\.lol/|https://boldb\.site/", href):
            continue
        seen.add(href)
        label = re.sub(r"\s+", " ",
                       htmllib.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        out.append({"label": label, "url": href})
    return out


def hcloud_servers(hshare_url: str) -> list[str]:
    """Landing page -> hcloud.ink wrapper -> the four workers.dev file servers."""
    page = _get(hshare_url, referer="https://mvlink.blog/").text
    servers: list[str] = []
    for m in re.finditer(r'href="(https://hcloud\.ink/redirect\.php\?url=[^"]+)"', page):
        wrapper = htmllib.unescape(m.group(1))
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(wrapper).query).get("url", [""])[0]
        inner = _b64(q)
        try:
            body = _get(inner, referer=hshare_url).text
        except Exception:
            continue
        servers += [htmllib.unescape(u) for u in WORKERS.findall(body)]
    return list(dict.fromkeys(servers))


def other_hosts(hshare_url: str) -> dict:
    """The non-hcloud buttons, kept for diagnostics."""
    page = _get(hshare_url, referer="https://mvlink.blog/").text
    return {
        "gdshine": re.findall(r"https://gdshine\.org/s/[A-Za-z0-9_-]+", page),
        "gdirect": re.findall(r"https://gdirect\.online/redirect\.php\?id=[^\"'<\s]+", page),
    }


# --------------------------------------------------------------------------- resolve

def resolve(film_url: str, *, row: int = 0, server: int = 0) -> dict:
    pubs = files(film_url)
    if not pubs:
        return {"ok": False, "error": "no Episode List / Download Links button", "film": film_url}
    errs = []
    for pub in pubs:
        try:
            rows = hshare_pages(pub["url"])
        except Exception as e:
            errs.append(f"{pub['url']}: {e}")
            continue
        for r in rows[row:]:
            try:
                servers = hcloud_servers(r["url"])
            except Exception as e:
                errs.append(f"{r['url']}: {e}")
                continue
            if not servers:
                errs.append(f"{r['url']}: no hcloud.ink servers (gdshine-only row?)")
                try:
                    extra = other_hosts(r["url"])
                except Exception:
                    extra = {}
                if extra:
                    errs.append(f"{r['url']}: hosts={extra}")
                continue
            return {"ok": True, "film": film_url, "publisher": pub["label"],
                    "row": r["label"], "direct_url": servers[min(server, len(servers) - 1)],
                    "servers": len(servers), "publisher_url": pub["url"],
                    "row_url": r["url"]}
    return {"ok": False, "film": film_url, "errors": errs[:6]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--search", metavar="QUERY")
    ap.add_argument("--files", metavar="FILM_URL")
    ap.add_argument("--query", metavar="QUERY")
    ap.add_argument("--row", type=int, default=0)
    ap.add_argument("--server", type=int, default=0)
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--cap-mib", type=float, default=3.0)
    a = ap.parse_args(argv)

    if a.search:
        print(json.dumps(search(a.search), indent=2, ensure_ascii=False))
        return 0
    if a.files:
        print(json.dumps(files(a.files), indent=2, ensure_ascii=False))
        return 0
    if a.query:
        res = resolve(movie_url(a.query), row=a.row, server=a.server)
        if a.verify and res.get("ok"):
            import sweep_verify
            res["verify"] = sweep_verify.verify(res["direct_url"], a.cap_mib,
                                                referer="https://hcloud.ink/")
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str)[:3500])
        return 0 if res.get("ok") else 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
