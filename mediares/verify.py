"""Ask the server for one byte before believing a link.

The failure this exists for: a URL that answers 200 with a small HTML page
instead of the film. Every resolver that hands a link to a downloader without
this check eventually hands it a login wall or an "expired" page, and the
download fails ten seconds later for the wrong reason.

A ranged GET of one byte is enough to learn the status, the mime type, the total
size (from ``Content-Range``) and the address everything finally landed on.
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

HTML_MIMES = ("text/html", "application/xhtml")


@dataclass
class Probe:
    ok: bool
    status: int = 0
    mime: str = ""
    size: int | None = None
    final_url: str = ""
    ranges: bool = False
    reason: str = ""


def _size_from(resp):
    """Total size from a 206's Content-Range, else a 200's Content-Length."""
    cr = resp.headers.get("Content-Range") or ""
    if "/" in cr:
        total = cr.rsplit("/", 1)[-1].strip()
        if total.isdigit():
            return int(total)
    cl = resp.headers.get("Content-Length")
    if resp.status_code == 200 and cl and cl.isdigit():
        return int(cl)
    return None


def probe(url, headers=None, timeout=20, session=None):
    h = {"User-Agent": UA, "Range": "bytes=0-0", "Accept": "*/*"}
    h.update(headers or {})
    s = session or requests
    try:
        r = s.get(url, headers=h, stream=True, allow_redirects=True, timeout=timeout)
    except requests.RequestException as exc:
        return Probe(False, reason=f"request failed: {exc}")

    try:
        mime = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        size = _size_from(r)
        ranges = (r.headers.get("Accept-Ranges") or "").lower() == "bytes"

        if r.status_code not in (200, 206):
            return Probe(False, r.status_code, mime, size, r.url, ranges,
                         f"HTTP {r.status_code}")
        if any(mime.startswith(x) for x in HTML_MIMES):
            return Probe(False, r.status_code, mime, size, r.url, ranges,
                         "answered with a page, not a file")
        return Probe(True, r.status_code, mime, size, r.url, ranges)
    finally:
        r.close()
