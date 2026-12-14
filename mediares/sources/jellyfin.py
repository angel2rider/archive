"""Jellyfin — your own media server.

The opposite of every other source in this folder: there is no HTML, no
interstitial and nothing to work out. The server is yours, the token is yours,
and the file URL is one the server documents. What makes it its own adapter is
that it is reachable only through configuration (``JELLYFIN_URL`` and an API
key), and its ids are 32-character hex that appear inside a URL that is usually
a client-side route.

Set:
    JELLYFIN_URL       http://192.168.1.10:8096   (no trailing /)
    JELLYFIN_API_KEY   a key from Dashboard -> API Keys
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlparse

import requests

from ..models import Candidate, Link, ResolveResult

NAME = "jellyfin"
LABEL = "Jellyfin (your own server)"
URL_HINTS = ()

ITEM_ID = re.compile(r"\b([0-9a-fA-F]{32})\b")


def _base():
    return (os.environ.get("JELLYFIN_URL") or "").rstrip("/")


def _token():
    return os.environ.get("JELLYFIN_API_KEY") or os.environ.get("JELLYFIN_TOKEN") or ""


def availability():
    if not _base():
        return False, "set JELLYFIN_URL"
    if not _token():
        return False, "set JELLYFIN_API_KEY"
    return True, ""


def _headers():
    # Jellyfin accepts the token either way; the query form is used below
    # because the stream endpoint already carries it.
    return {"X-Emby-Token": _token(), "Accept": "application/json"}


def matches(url):
    base = _base()
    if not base:
        return False
    return (urlparse(url).netloc or "").lower() == (urlparse(base).netloc or "").lower()


def item_id(url):
    m = ITEM_ID.search(url)
    return m.group(1) if m else ""


def _api(path, timeout, **params):
    base = _base()
    if not base:
        return None
    params.setdefault("api_key", _token())
    try:
        r = requests.get(base + path, params=params, timeout=timeout,
                         headers=_headers())
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError):
        return None


def resolve(url, timeout=20):
    result = ResolveResult(NAME, url)
    ok, why = availability()
    if not ok:
        result.notes.append(f"jellyfin not configured: {why}")
        return result

    iid = item_id(url)
    if not iid:
        result.notes.append("no 32-character item id in that URL")
        return result

    item = _api(f"/Items/{iid}", timeout,
                Fields="Path,MediaSources,MediaStreams,Container")
    if not item:
        result.notes.append("server returned nothing for that item")
        return result

    result.title = item.get("Name") or iid
    base = _base()

    for src in item.get("MediaSources") or []:
        sid = src.get("Id") or ""
        size = src.get("Size")
        container = (src.get("Container") or "").lower()
        # static=true asks the server for the file itself, not a transcode
        stream = f"{base}/Videos/{iid}/stream?static=true&api_key={_token()}"
        if sid:
            stream += f"&mediaSourceId={sid}"
        result.links.append(Link(
            source=NAME,
            url=stream,
            label=src.get("Name") or container or "file",
            server=urlparse(base).netloc,
            size_bytes=int(size) if size else None,
            mime=f"video/{container}" if container in ("mp4", "mkv", "webm") else "",
            note=", ".join(x for x in (
                "static stream" if not sid else "static stream, mediaSourceId",
                src.get("Path") or "",
            ) if x),
        ))

    if not result.links:
        result.notes.append("item has no media sources (is the library mounted?)")
    return result


def search(query, limit=10, timeout=20):
    ok, _ = availability()
    if not ok:
        return []

    data = _api("/Items", timeout,
                searchTerm=query, Recursive="true", IncludeItemTypes="Movie,Episode",
                Fields="Path", Limit=str(limit))
    if not data:
        return []

    out = []
    for item in data.get("Items") or []:
        iid = item.get("Id") or ""
        if not iid:
            continue
        year = item.get("ProductionYear")
        out.append(Candidate(
            source=NAME,
            title=item.get("Name") or iid,
            url=f"{_base()}/web/#/details?id={iid}",
            year=int(year) if year else None,
            cid=iid,
            extra={"type": item.get("Type") or "", "path": item.get("Path") or ""},
        ))
    return out
