"""Internet Archive — public-domain films, open collections, uploads you own.

Three things make this source unlike any other, and they are why it needs its
own adapter rather than a shared "find the video" step:

  * the item, not the file, is the unit: one identifier holds one file or forty,
    so "resolve" returns every playable file it found and lets the caller pick;
  * the file list comes from a metadata API (``/metadata/<id>``), never from
    parsing the details page — the page is rendered by JavaScript;
  * some items are borrow-only (``access-restricted-item``), where no direct
    link exists at all until an account takes a loan. That is reported as such
    instead of as a broken link, because the fix is completely different.

Accepted URLs: ``/details/<id>``, ``/download/<id>/<file>``, ``/embed/<id>``,
or a bare identifier.
"""

from __future__ import annotations

import os
import re
from urllib.parse import quote, unquote, urlparse

import requests

from ..models import Candidate, Link, ResolveResult, human_size
from ..verify import UA

NAME = "archive_org"
LABEL = "Internet Archive (public-domain and open items)"
URL_HINTS = ("archive.org",)

METADATA = "https://archive.org/metadata/{cid}"
SEARCH = "https://archive.org/advancedsearch.php"
DOWNLOAD = "https://archive.org/download/{cid}/{name}"

VIDEO_EXT = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".ogv",
             ".mpg", ".mpeg", ".ts", ".flv")
AUDIO_EXT = (".mp3", ".flac", ".ogg", ".m4a", ".wav", ".opus")

# derivatives and sidecars that outnumber the real files on most items
SKIP = (".torrent", "_files.xml", "_meta.xml", "_reviews.xml", ".jpg", ".jpeg",
        ".png", ".gif", ".svg", ".pdf", ".txt", ".djvu", ".epub", ".zip",
        ".xml", ".json", ".sqlite", ".sqlite3", ".log", ".csv", ".srt",
        ".vtt", ".nfo")

ITEM_URL = re.compile(r"archive\.org/(?:details|download|embed|stream)/([^/?#]+)")
BARE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,}$")


def availability():
    return True, ""


def matches(url):
    host = (urlparse(url).netloc or "").lower()
    return host.endswith("archive.org")


def identifier(url):
    """The item identifier, from any of the archive.org URL shapes."""
    m = ITEM_URL.search(url)
    if m:
        return unquote(m.group(1))
    parsed = urlparse(url)
    if not parsed.netloc and BARE_ID.match(url):
        return url
    return ""


def _get(url, timeout, **params):
    try:
        r = requests.get(url, params=params or None, timeout=timeout,
                          headers={"User-Agent": UA, "Accept": "application/json"})
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError):
        return None


def _metadata(cid, timeout):
    return _get(METADATA.format(cid=quote(cid)), timeout)


def _kind(name):
    ext = os.path.splitext(name)[1].lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return ""


def resolve(url, timeout=20):
    cid = identifier(url)
    result = ResolveResult(NAME, url)

    if not cid:
        result.notes.append("no item identifier in that URL")
        return result

    meta = _metadata(cid, timeout)
    if not meta:
        result.notes.append(f"metadata API returned nothing for {cid}")
        return result

    fields = meta.get("metadata") or {}
    result.title = fields.get("title") or cid

    # borrow-only: there is no link to find, and no amount of parsing finds one
    if str(fields.get("access-restricted-item", "")).lower() == "true" or meta.get("is_dark"):
        result.notes.append(
            "item is borrow-only (lending library): no direct link without a loan"
        )
        return result

    files = meta.get("files") or []
    if not files:
        result.notes.append("item has no files listed")
        return result

    picks = []
    for f in files:
        name = (f.get("name") or "").strip()
        if not name or "/" not in name and any(s in name.lower() for s in SKIP):
            continue
        kind = _kind(name)
        if not kind:
            continue
        try:
            size = int(f.get("size") or 0)
        except ValueError:
            size = 0
        picks.append((kind, name, size, f.get("format") or ""))

    if not picks:
        result.notes.append(f"no playable files among the {len(files)} listed")
        return result

    # video first, then the largest of each kind
    picks.sort(key=lambda p: (0 if p[0] == "video" else 1, -(p[2] or 0)))

    for kind, name, size, fmt in picks:
        result.links.append(Link(
            source=NAME,
            url=DOWNLOAD.format(cid=quote(cid), name=quote(name)),
            label=name,
            server="archive.org",
            size_bytes=size or None,
            mime="video/" + os.path.splitext(name)[1].lstrip(".").lower()
            if kind == "video" else "audio/" + os.path.splitext(name)[1].lstrip(".").lower(),
            note=", ".join(x for x in (kind, fmt, human_size(size)) if x),
        ))

    return result


def search(query, limit=10, timeout=20):
    params = [
        ("q", f'title:({query}) AND mediatype:(movies OR audio)'),
        ("fl[]", "identifier"),
        ("fl[]", "title"),
        ("fl[]", "year"),
        ("fl[]", "mediatype"),
        ("rows", str(limit)),
        ("page", "1"),
        ("output", "json"),
    ]
    try:
        r = requests.get(SEARCH, params=params, timeout=timeout,
                         headers={"User-Agent": UA, "Accept": "application/json"})
        r.raise_for_status()
        docs = (r.json().get("response") or {}).get("docs") or []
    except (requests.RequestException, ValueError):
        return []

    out = []
    for d in docs:
        cid = d.get("identifier") or ""
        if not cid:
            continue
        year = d.get("year")
        out.append(Candidate(
            source=NAME,
            title=d.get("title") or cid,
            url=f"https://archive.org/details/{cid}",
            year=int(year) if str(year).isdigit() else None,
            cid=cid,
            extra={"mediatype": d.get("mediatype") or ""},
        ))
    return out
