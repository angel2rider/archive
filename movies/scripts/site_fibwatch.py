"""Fibwatch -> direct Matroska URL on BunnyCDN. No browser.

`fibwatch.art` is a PlayTube-clone streaming site. Each `/watch/<slug>_<token>.html`
page embeds exactly one file::

    <source src="https://owerg.b-cdn.net/s3/upload/videos/2026/08/[Fibwatch.Com]...mkv">

A plain GET on that URL works with `Referer: https://fibwatch.art/` and *nothing else* -
no token, no cookie, no signature, no JS. Without the Referer it is `403` (BunnyCDN
hotlink protection). Range is honoured (`206`), so the file is resumable.

Catalogue is search-driven only: `/search?keyword=` returns at most 20 hits and
`&page=2` is ignored; category pages give ~20 items with no pagination. So use
``search()`` with a title from `queue.db`, then ``resolve()`` the chosen page.

Note the `<source>` says ``type="video/mp4"`` but the bytes are Matroska
(``1a45dfa3``). Trust the magic.

CLI::

    python scripts/site_fibwatch.py search alpha
    python scripts/site_fibwatch.py resolve "https://fibwatch.art/watch/alpha-...html"
    python scripts/site_fibwatch.py resolve <url> --verify
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import urllib.parse

BASE = "https://fibwatch.art"
IMPERSONATE = "chrome"
HEADERS = {
    "Referer": BASE + "/",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

SOURCE = re.compile(r'<source\s+src="([^"]+)"', re.I)
WATCH = re.compile(r'(?:https://fibwatch\.art)?(/watch/[^\'"&\s]+\.html)')
TITLE = re.compile(r"<title>([^<]*)</title>", re.I)
H1 = re.compile(r'<h1[^>]*>(.*?)</h1>', re.S | re.I)
MAGIC_MP4 = b"ftyp"
MAGIC_MKV = b"\x1aE\xdf\xa3"


def _session():
    from curl_cffi import requests as cr

    return cr.Session(impersonate=IMPERSONATE)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()


def search(query: str, session=None) -> list[dict]:
    """Return up to 20 {title, url} pairs. No token, no auth."""
    s = session or _session()
    r = s.get(f"{BASE}/search", params={"keyword": query}, headers=HEADERS, timeout=30)
    r.raise_for_status()
    # results are rendered with a bare link plus a titled anchor for the same href
    seen: dict[str, str] = {}
    for href, text in re.findall(
        r'href="(https://fibwatch\.art/watch/[^"]+)"[^>]*>(.*?)</a>', r.text, re.S
    ):
        label = _clean(text)
        if label and href not in seen:
            seen[href] = label
        else:
            seen.setdefault(href, "")
    # SEO/help videos are site-internal; drop them
    out = []
    for url, label in seen.items():
        if not label:
            continue
        out.append({"title": label, "url": url})
    return out[:20]


def resolve(page_url: str, session=None) -> dict:
    """Page URL -> {'url': ..., 'container': 'mkv', 'size': ...}. Raises if nothing found."""
    s = session or _session()
    if page_url.startswith("/"):
        page_url = BASE + page_url
    r = s.get(page_url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    srcs = SOURCE.findall(r.text)
    if not srcs:
        raise RuntimeError(f"no <source src=...> on {page_url}")
    raw = srcs[0]
    # percent-encode the basename: filenames carry '[', '(', ')' and spaces
    p = urllib.parse.urlsplit(raw)
    url = urllib.parse.urlunsplit(
        (p.scheme, p.netloc, urllib.parse.quote(urllib.parse.unquote(p.path), safe="/"),
         p.query, "")
    )
    t = TITLE.search(r.text)
    h = H1.search(r.text)
    return {
        "url": url,
        "container": "mkv" if url.lower().endswith(".mkv") else "mp4",
        "title": _clean(h.group(1)) if h else (_clean(t.group(1)) if t else ""),
        "page": page_url,
        "headers": {"Referer": BASE + "/"},
    }


def verify(url: str, nbytes: int = 3 * 1024 * 1024, session=None) -> dict:
    """Fetch up to `nbytes` with a Range header, break early, close. Returns magic/mime."""
    s = session or _session()
    t0 = time.time()
    n = 0
    first = b""
    r = s.get(
        url,
        headers={**HEADERS, "Range": f"bytes=0-{max(nbytes - 1, 0)}"},
        stream=True,
        timeout=60,
    )
    status = r.status_code
    mime = r.headers.get("content-type")
    total = r.headers.get("content-range", "").rsplit("/", 1)[-1] or r.headers.get("content-length")
    if status >= 400:
        body = r.content[:300]
        raise RuntimeError(f"HTTP {status} body={body!r}")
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
        container = "matroska"
    elif first[4:8] == MAGIC_MP4:
        container = "mp4"
    else:
        container = "unknown"
    return {
        "status": status,
        "bytes_read": n,
        "magic": first[:12].hex(),
        "container": container,
        "content_type": mime,
        "total_bytes": total,
        "mib_per_s": round(n / dt / 1048576, 2) if dt else None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["search", "resolve", "categories"])
    ap.add_argument("value", nargs="?", default="")
    ap.add_argument("--verify", action="store_true", help="fetch 3 MiB and print magic")
    a = ap.parse_args(argv)

    if a.command == "categories":
        print("see reports/fibwatch.md §4 for the category id table")
        return 0

    if a.command == "search":
        for hit in search(a.value):
            print(f"{hit['title'][:70]:70s}  {hit['url']}")
        return 0

    info = resolve(a.value)
    print(f"title     {info['title']}")
    print(f"container {info['container']}")
    print(f"url       {info['url']}")
    if a.verify:
        v = verify(info["url"])
        for k, val in v.items():
            print(f"  {k:13s} {val}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
