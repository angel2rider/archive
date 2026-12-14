"""A URL that already points at the file.

No site logic at all: this is the adapter for hosts that hand the bytes over
directly — your own web server, a signed object-storage URL, a CDN origin. It
claims a URL only when the path ends in a media extension, and it still asks the
server for one byte before believing the link, because an object store answers a
deleted key with its own HTML error page.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

from ..models import Link, ResolveResult
from ..verify import probe

NAME = "direct"
LABEL = "Direct file URL (your server, object storage, CDN)"
URL_HINTS = ()

EXT = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".ogv", ".mpg",
       ".mpeg", ".ts", ".mp3", ".flac", ".ogg", ".m4a", ".wav")


def availability():
    return True, ""


def matches(url):
    return os.path.splitext(urlparse(url).path)[1].lower() in EXT


def resolve(url, timeout=20):
    result = ResolveResult(NAME, url)
    p = probe(url, timeout=timeout)

    if not p.ok:
        result.notes.append(p.reason or "server did not return a file")
        return result

    result.title = os.path.basename(urlparse(p.final_url or url).path)
    result.links.append(Link(
        source=NAME,
        url=p.final_url or url,
        label=result.title,
        server=urlparse(p.final_url or url).netloc,
        size_bytes=p.size,
        mime=p.mime,
        verified=True,
        note="ranged GET ok" + (", resumable" if p.ranges else ""),
    ))
    return result
