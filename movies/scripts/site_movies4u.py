"""Movies4u (live at ``movies4u.one``) -> fresh Google file URL. No browser.

The registry entry for movies4u was a placeholder (``https://www.google.com``). The live
site is **movies4u.one**, a DataLifeEngine DDL site. (``movies4u.best`` — the canonical
host in its own sitemap — does not resolve; ``movies4u.shop`` and ``movies4u.cfd`` are
different sites.)

Verified chain (status codes from a live run, 2026-12-13)::

    GET https://movies4u.one/<id>-<slug>.html                 200  67 KB
        -> 3x <a href="https://nexdrive.help/genxfm<19d>/">   (480p / 720p / 1080p)
    GET https://nexdrive.help/genxfm<...>/                    200  static lander, title holds the size
        -> <a href="https://fast-dl.one/dl/<code>">                  "G-Direct [Instant]"
        -> <a href="https://vgmlinks.live/<code>">                   "VGMLINKS" - reCAPTCHA+Turnstile, DO NOT USE
    GET https://fast-dl.one/dl/<code>                         200  <a href="dl.php?code=..&secret=..">
    GET https://fast-dl.one/dl/dl.php?code=..&secret=..       302  Location: video-downloads.googleusercontent.com/...
    GET <that URL>                                            200  video/mkv, magic 1a45dfa3

Two gotchas, both silent:

1. The button href is **relative to ``/dl/``**, not to the origin. ``/dl.php`` is a 404
   with a 1,547-byte error page that looks like an expired token; ``/dl/dl.php`` is the
   real endpoint and returns 302.
2. Range is ignored on the Google host (200, no Content-Range), so ``verify()`` streams
   and breaks early. Use ``HEAD`` for the size.

The minted Google URL is bound to the IP+session that minted it - mint inside the runner.

CLI::

    python scripts/site_movies4u.py search "kalinga"
    python scripts/site_movies4u.py files <movie-page-url>
    python scripts/site_movies4u.py resolve <nexdrive-url> [--verify]
    python scripts/site_movies4u.py chain <movie-page-url> [--verify]
"""

from __future__ import annotations

import argparse
import html
import re
import sys
import time

BASE = "https://movies4u.one"
IMPERSONATE = "chrome"

POST = re.compile(r'href="(https://movies4u\.one/(\d+)-[^"]+\.html)"')
NEX = re.compile(r'href="(https://nexdrive\.help/[^"]+)"')
FASTDL = re.compile(r'href="(https://fast-dl\.(?:one|lol)/dl/[^"]+)"')
FASTDL_ANY = re.compile(r'https://fast-dl\.(?:one|lol)/dl/')
ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
BUTTON = re.compile(r'href="(dl\.php[^"]*)"')
TITLE = re.compile(r"<title[^>]*>([^<]*)</title>", re.I)
SIZE = re.compile(r'(\d+(?:\.\d+)?\s*(?:MB|GB))', re.I)
MAGIC_MKV = b"\x1aE\xdf\xa3"
MAGIC_MP4 = b"ftyp"


def _session():
    from curl_cffi import requests as cr

    return cr.Session(impersonate=IMPERSONATE)


def search(query: str, session=None, limit: int = 30) -> list[dict]:
    """DLE search. No token, no auth."""
    s = session or _session()
    r = s.get(
        f"{BASE}/index.php",
        params={"do": "search", "subaction": "search", "story": query},
        timeout=30,
    )
    r.raise_for_status()
    out, seen = [], set()
    for url, pid in POST.findall(r.text):
        if pid in seen:
            continue
        seen.add(pid)
        out.append({"id": pid, "url": url, "title": _slug_title(url)})
    return out[:limit]


def _slug_title(url: str) -> str:
    m = re.search(r"/\d+-(.+)\.html$", url)
    return m.group(1).replace("-", " ") if m else url


def files(page_url: str, session=None) -> list[dict]:
    """Movie page -> per-quality buttons.

    Two shapes exist in the wild and both must be handled:

    * **older / most posts** - the page links three ``nexdrive.help/genxfm<19d>/``
      landers; each lander then carries one ``fast-dl`` button.
    * **some posts** (e.g. ``/3451-maarrich-…html``) - the page links ``fast-dl``
      *directly*, three codes side by side plus three ``vgmlinks`` mirrors, with the
      size in the anchor text (``Click Here To Download [ 900 MB]``). No lander at all.
    """
    s = session or _session()
    r = s.get(page_url, timeout=30)
    r.raise_for_status()

    out, seen = [], set()
    for url in NEX.findall(r.text):
        if url in seen:
            continue
        seen.add(url)
        land = s.get(url, timeout=30, headers={"Referer": BASE + "/"})
        t = TITLE.search(land.text)
        label = t.group(1).strip() if t else ""
        sm = SIZE.search(label)
        out.append(
            {
                "lander": url,
                "label": label,
                "size": sm.group(1).upper() if sm else "",
                "fastdl": (FASTDL.findall(land.text) or [None])[0],
            }
        )
    if out:
        return out

    # no nexdrive landers -> the fast-dl buttons are on the film page itself
    for m in ANCHOR.finditer(r.text):
        href = html.unescape(m.group(1))
        if not FASTDL_ANY.match(href) or href in seen:
            continue
        seen.add(href)
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        sm = SIZE.search(text)
        out.append(
            {
                "lander": href,          # resolve() accepts a fast-dl URL directly
                "label": text,
                "size": sm.group(1).upper() if sm else "",
                "fastdl": href,
            }
        )
    return out


def resolve(lander_url: str, session=None) -> dict:
    """nexdrive lander (or a direct fast-dl URL) -> minted Google file URL."""
    s = session or _session()
    if FASTDL_ANY.match(lander_url):
        # some posts link fast-dl directly - there is no lander to read a title from
        fastdl, land, lander_url = lander_url, None, ""
    else:
        land = s.get(lander_url, timeout=30, headers={"Referer": BASE + "/"})
        land.raise_for_status()
        fastdl = (FASTDL.findall(land.text) or [None])[0]
        if not fastdl:
            raise RuntimeError(f"no fast-dl link on {lander_url} (vgmlinks is captcha-only)")

    page = s.get(fastdl, timeout=30, headers={"Referer": lander_url or BASE + "/"})
    page.raise_for_status()
    btn = BUTTON.findall(page.text)
    if not btn:
        raise RuntimeError(f"no download button on {fastdl}")

    # the href is relative to /dl/  -- resolving against / gives a misleading 404
    origin = re.match(r"https://[^/]+", fastdl).group(0)
    target = origin + "/dl/" + html.unescape(btn[0])
    g = s.get(target, timeout=30, allow_redirects=False, headers={"Referer": fastdl})
    loc = g.headers.get("location")
    if g.status_code != 302 or not loc:
        raise RuntimeError(f"mint failed: HTTP {g.status_code} {g.text[:200]!r}")

    h = s.head(loc, timeout=30, headers={"Referer": origin + "/"})
    t = TITLE.search(land.text) if land is not None else None
    sm = SIZE.search(t.group(1)) if t else None
    return {
        "url": loc,
        "content_type": h.headers.get("content-type"),
        "total_bytes": h.headers.get("content-length"),
        "label": t.group(1).strip() if t else "",
        "size_label": sm.group(1).upper() if sm else "",
        "headers": {"Referer": origin + "/"},
    }


def verify(url: str, nbytes: int = 3 * 1024 * 1024, session=None) -> dict:
    """Read up to nbytes, break early, close. Range is ignored here, so early-break matters."""
    s = session or _session()
    t0 = time.time()
    n = 0
    first = b""
    r = s.get(url, stream=True, timeout=60, headers={"Referer": "https://fast-dl.one/"})
    if r.status_code >= 400:
        body = r.content[:300]
        raise RuntimeError(f"HTTP {r.status_code} body={body!r}")
    mime = r.headers.get("content-type")
    total = r.headers.get("content-length")
    try:
        for chunk in r.iter_content(262144):
            if not chunk:
                break
            if not first:
                first = chunk[:16]
            n += len(chunk)
            if n >= nbytes:
                break
    finally:
        r.close()
        s.close()
    dt = time.time() - t0
    if first.startswith(MAGIC_MKV):
        c = "matroska"
    elif first[4:8] == MAGIC_MP4:
        c = "mp4"
    else:
        c = "unknown"
    return {
        "bytes_read": n,
        "magic": first[:12].hex(),
        "container": c,
        "content_type": mime,
        "total_bytes": total,
        "mib_per_s": round(n / dt / 1048576, 2) if dt else None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["search", "files", "resolve", "chain"])
    ap.add_argument("value")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--quality", default="1080", help="substring to match, default 1080")
    a = ap.parse_args(argv)

    if a.command == "search":
        for hit in search(a.value):
            print(f"{hit['id']:>8s}  {hit['title'][:62]:62s}  {hit['url']}")
        return 0

    if a.command == "files":
        for f in files(a.value):
            print(f"{f['size']:>8s}  {f['label'][:60]:60s}  {f['lander']}")
        return 0

    if a.command == "chain":
        cands = files(a.value)
        pick = next((f for f in cands if a.quality in f["label"]), None)
        if pick is None and cands:
            # the direct fast-dl variant labels buttons by size only ("[ 900 MB]"), so
            # fall back to size rank: 1080 = largest, 720 = middle, 480 = smallest
            def _bytes(sz: str) -> float:
                m = re.match(r"([\d.]+)\s*([KMG])B", sz or "")
                return float(m.group(1)) * {"K": 1e3, "M": 1e6, "G": 1e9}[m.group(2)] if m else 0.0

            ranked = sorted(cands, key=lambda f: _bytes(f["size"]), reverse=True)
            rank = {"2160": 0, "1080": 0, "720": min(1, len(ranked) - 1),
                    "480": min(2, len(ranked) - 1)}
            pick = ranked[min(rank.get(a.quality, 0), len(ranked) - 1)]
        if not pick:
            print("no nexdrive / fast-dl links on that page", file=sys.stderr)
            return 1
        print(f"picked: {pick['label']}")
        info = resolve(pick["lander"])
    else:
        info = resolve(a.value)

    for k, v in info.items():
        print(f"{k:13s} {v}")
    if a.verify:
        for k, v in verify(info["url"]).items():
            print(f"  {k:13s} {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
