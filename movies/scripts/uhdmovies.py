"""Resolve UHDMovies (+ the whole MoviesMod family) `?sid=` links to a direct video URL.

No browser, no JS engine, no captcha, no account, no torrent.  Everything below is
HTTP with ``curl_cffi`` (TLS impersonation only -- that is what gets past Cloudflare's
bot check on this host).

THE GATE CHAIN
==============

A UHDMovies download button does not link to a file.  It links to
``https://en.thenaukriadda.in/?sid=<b64>`` -- a *hidden-form gate* (WordPress theme
``linkpilot_decryptor``).  Live hop sequence (status codes from a real run,
2026-12-12)::

    GET  https://en.thenaukriadda.in/?sid=<b64>                     200  "Please wait..."
         -> <form method="POST" action="https://en.thenaukriadda.in/">
            <input type="hidden" name="_lp_http" value="<b64>">
         (Set-Cookie: lp_ck_test=1 -- a cookie-support probe, deleted on the next hop)
    POST https://en.thenaukriadda.in/           _lp_http=<b64>      200  decoy article page
         -> <form method="POST" action="/<random-article-slug>/">
            <input name="_lp_http2" ...> <input name="_lp_token" ...>
            <input name="_lp_chain" ...> <input name="_lp_hop_index" value="1">
         (Set-Cookie: lp_ck_test=deleted)
    POST https://en.thenaukriadda.in/<slug>/    all four _lp_* fields 200  gate stage 2
         -> page runs ``sc("lp-<id>","<blob>",60)`` in JS and holds a JS-built button
            href  https://en.thenaukriadda.in/?lp_go=lp-<id>
    GET  https://en.thenaukriadda.in/?lp_go=lp-<id>                 200  "Please wait..."
         -> <script>location.replace('https:\\/\\/driveseed.org\\/r?key=..&id=..')</script>
    GET  https://driveseed.org/r?key=..&id=..                       200  <20ms, tiny
         -> <script>window.location.replace("/file/<fid>")</script>
    GET  https://driveseed.org/file/<fid>                           200  real file page
         -> filename in <title>, size in og:title ("- 22.02GB")
         -> <a> "Instant Download"  href https://cdn.video-gen.xyz/<blob>::<sig>
    GET  https://cdn.video-gen.xyz/<blob>::<sig>                    302
         -> Location: https://video-seed.dev/?url=<urlencoded google video URL>
    GET  https://video-seed.dev/?url=<...>                          200  player shell
         -> the ``url=`` query parameter, URL-decoded, IS the file
    GET  https://video-downloads.googleusercontent.com/<blob>       200  video/mkv

The gate is generic: UHDMovies, MoviesMod and MoviesLeech all emit the same
``?sid=`` / ``_lp_*`` / ``lp_go`` shape.  Mechanism source: ``Latrixz/cloudstream-asian``,
``sources/_mod-common/com/csasian/mod/ModFiles.kt`` (``passGate``), quoted in
``reports/prior-art.md``.

THE THREE GOTCHAS (each one breaks the chain on its own)
=======================================================

1. **No cookie jar, and no automatic redirects.**
   The gate's key cookie is set by *JavaScript* (``sc("lp-...","...",60)``), so any
   client that owns a cookie jar never has it -- and OkHttp/requests' jars also
   overwrite a hand-written ``Cookie`` header.  We keep a plain ``dict`` and build
   the ``Cookie`` header ourselves on every hop, and we read every ``Set-Cookie``
   header ourselves (``lp_ck_test`` is set then deleted -- both matter to the
   server's own cookie-support probe).  ``allow_redirects=False`` everywhere:
   a redirect is a hop we must see, not something to be silently followed.

2. **Pick files by filename, not by link order.**
   The article body is full of description links that also carry ``?sid=``
   (genres, "UHDMOVIES", "4K Movies", "3D Movies", ...).  The real ones are the
   ``maxbutton-1`` G-Drive buttons, and the only reliable identifier is the text
   node *upstream* of them: an info line ending in ``[ 22.02 GB ]``, whose first
   line is the release name.  :func:`files` walks text nodes in document order,
   remembers the last ``name + [size]`` it saw, and only then accepts an anchor
   whose href matches ``[?&]sid=``.

3. **A ``?sid=`` link is single-use / short-lived.**
   This is the one that cost the most time and is *not* in the Kotlin source: if
   you replay an ``sid`` captured a minute ago the chain still walks its hops
   happily, but the final ``?lp_go=`` hop answers ``200 "Session expired"``.  So
   :func:`files` always re-fetches the movie page for a fresh ``sid`` and
   :func:`resolve` refuses to report success unless it got a ``location.replace``
   out of the ``lp_go`` hop -- a "Session expired" page is a hard error, never a
   partial success.

Files may land on one of two driveseed buttons:

* ``Cloud Download`` -> already a direct ``pub-*.r2.dev`` R2 object (best, no hop).
* ``Instant Download`` -> ``cdn.video-gen.xyz/...`` which 302s to
  ``video-seed.dev/?url=<google video URL>``; the decoded ``url=`` parameter is
  the playback URL (this is what UHDMovies serves today).

CLI
===

::

    python scripts/uhdmovies.py --search "Thunderbolts 2025"
    python scripts/uhdmovies.py --files "<movie page url>"
    python scripts/uhdmovies.py --gate "<en.thenaukriadda.in/?sid=... url>"
    python scripts/uhdmovies.py --resolve "<sid url>" --verify
    python scripts/uhdmovies.py --query "Thunderbolts 2025" --verify   # search->files->resolve

``--verify`` fetches ``--verify-bytes`` (default 3 MiB) with a Range request,
breaks early and closes the connection; it never downloads a whole film.
"""

from __future__ import annotations

import argparse
import html as htmllib
import json
import re
import sys
import urllib.parse
from dataclasses import dataclass, field

try:
    from curl_cffi import requests as cffi
except ImportError:  # pragma: no cover
    cffi = None

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
IMPERSONATE = "chrome"
TIMEOUT = 40

# --- gate regexes (verbatim shape from ModFiles.kt) -------------------------
FORM = re.compile(r'<form[^>]*method="POST"[^>]*action="([^"]+)"[^>]*>(.*?)</form>',
                  re.I | re.S)
HIDDEN = re.compile(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"')
SET_COOKIE_JS = re.compile(r'''(?:sc|s_343)\(\s*["']([\w-]+)["']\s*,\s*["']([^"']+)["']''')
GO = re.compile(r'[?&](lp_go|go)=([\w-]+)')
REPLACE = re.compile(r'''location\.replace\(\s*["']([^"']+)["']''')
# <20 ms landing stubs use the other spelling
WINDOW_REPLACE = re.compile(r'''window\.location(?:\.href)?\s*=\s*["']([^"']+)["']''')
SID_IN_HREF = re.compile(r'[?&]sid=')

_MAX_HOPS = 6
MAGIC = {
    "matroska": bytes.fromhex("1a45dfa3"),
    "mp4": None,  # 'ftyp' at offset 4
}


class GateError(RuntimeError):
    """The gate refused somewhere; carries hop, status and a body snippet."""

    def __init__(self, message, *, hop=None, status=None, url=None, body=""):
        super().__init__(message)
        self.hop = hop
        self.status = status
        self.url = url
        self.body = (body or "")[:400]

    def __str__(self):
        bits = [super().__str__()]
        if self.hop is not None:
            bits.append(f"hop={self.hop}")
        if self.status is not None:
            bits.append(f"status={self.status}")
        if self.url:
            bits.append(f"url={self.url[:140]}")
        if self.body:
            bits.append(f"body={self.body!r}")
        return " | ".join(bits)


# ---------------------------------------------------------------------------
# HTTP plumbing: manual cookies, manual redirects
# ---------------------------------------------------------------------------

def _new_cookies() -> dict[str, str]:
    return {}


def _cookie_header(cookies: dict[str, str]) -> str | None:
    return "; ".join(f"{k}={v}" for k, v in cookies.items()) or None


def _absorb(cookies: dict[str, str], resp) -> None:
    """Apply every Set-Cookie on ``resp`` to our hand-held cookie dict.

    ``Max-Age=0`` / ``expires=1970`` (what the gate sends to delete its probe
    cookie) removes the entry; everything else is stored verbatim.
    """
    raw = []
    try:
        raw = resp.headers.get_list("set-cookie")  # curl_cffi
    except Exception:
        one = resp.headers.get("set-cookie")
        raw = [one] if one else []
    for header in raw:
        for piece in _split_set_cookie(header):
            first = piece.split(";")[0].strip()
            if "=" not in first:
                continue
            name, _, value = first.partition("=")
            name, value = name.strip(), value.strip()
            if not name:
                continue
            if value == "deleted" or "Max-Age=0" in piece and value == "":
                cookies.pop(name, None)
            else:
                cookies[name] = value


def _split_set_cookie(header: str) -> list[str]:
    """Split a possibly-comma-joined Set-Cookie header without breaking dates."""
    out, buf = [], ""
    for part in re.split(r",(?=\s*[A-Za-z0-9_\-\[\]]+=)", header):
        out.append(part.strip())
    return [p for p in out if p]


def _request(method, url, *, cookies, referer=None, data=None):
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if referer:
        headers["Referer"] = referer
    ck = _cookie_header(cookies)
    if ck:
        headers["Cookie"] = ck
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        headers["Origin"] = _origin(url)
    resp = cffi.request(method, url, headers=headers, data=data, timeout=TIMEOUT,
                        impersonate=IMPERSONATE, allow_redirects=False)
    _absorb(cookies, resp)
    return resp


def _origin(url: str) -> str:
    m = re.match(r"(https?://[^/]+)", url)
    return m.group(1) if m else url


def _abs(base: str, url: str) -> str:
    return urllib.parse.urljoin(base, url)


def _text(fragment: str) -> str:
    txt = re.sub(r"<(script|style)\b.*?</\1>", " ", fragment, flags=re.I | re.S)
    txt = re.sub(r"<br\s*/?>", "\n", txt, flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = htmllib.unescape(txt)
    txt = txt.replace("\xa0", " ")
    return re.sub(r"[ \t]+", " ", txt)


# ---------------------------------------------------------------------------
# 1. search / movie page
# ---------------------------------------------------------------------------

def search(query: str, limit: int = 10) -> list[dict]:
    """Return ``[{"title", "url"}]`` for UHDMovies search results."""
    url = "https://uhdmovies.ceo/search/" + urllib.parse.quote(query.strip())
    cookies = _new_cookies()
    resp = _request("GET", url, cookies=cookies, referer="https://uhdmovies.ceo/")
    final = url
    if resp.status_code in (301, 302, 303, 307, 308):
        final = _abs(url, resp.headers.get("location", ""))
        resp = _request("GET", final, cookies=cookies, referer=url)
    if resp.status_code != 200:
        raise GateError("search failed", status=resp.status_code, url=final,
                        body=resp.text)
    page = resp.text
    out, seen = [], set()
    for m in re.finditer(r'<a\b([^>]*)>(.*?)</a>', page, re.S | re.I):
        attrs, inner = m.group(1), m.group(2)
        hm = re.search(r'href="(https://uhdmovies\.ceo/[^"]+)"', attrs)
        if not hm:
            continue
        href = hm.group(1).split("#")[0]
        if href in seen or "download-" not in href:
            continue
        if "/search/" in href or "/page/" in href:
            continue
        seen.add(href)
        # card links wrap a thumbnail, so the label lives in the title= attribute
        tm = re.search(r'title="([^"]+)"', attrs)
        label = (htmllib.unescape(tm.group(1)) if tm else "").strip()
        if not label or label.lower().startswith("download from"):
            label = _text(inner).strip()
        if not label:
            label = href.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
        out.append({"title": re.sub(r"\s+", " ", label), "url": href})
        if len(out) >= limit:
            break
    return out


def movie_url(query: str) -> str:
    """First search hit for ``query``."""
    hits = search(query, limit=5)
    if not hits:
        raise GateError(f"no UHDMovies result for {query!r}")
    return hits[0]["url"]


# ---------------------------------------------------------------------------
# 2. the gate
# ---------------------------------------------------------------------------

def _gate_form(page: str):
    """First POST form that carries a hidden field starting with ``_``."""
    for f in FORM.finditer(page):
        fields = HIDDEN.findall(f.group(2))
        if any(name.startswith("_") for name, _ in fields):
            return f.group(1), {n: htmllib.unescape(v) for n, v in fields}
    return None, None


def gate(gate_url: str, *, referer="https://uhdmovies.ceo/", trace=None) -> str:
    """Walk the hidden-form gate chain and return the landed URL (driveseed).

    ``gate_url`` is a fresh ``.../?sid=...`` link.  ``sid`` links are one-shot:
    replaying an old one yields a final ``200 "Session expired"`` page, which is
    raised as :class:`GateError` with the exact hop.
    """
    cookies = _new_cookies()
    hop_log: list[dict] = trace if trace is not None else []

    page_url = gate_url
    resp = _request("GET", gate_url, cookies=cookies, referer=referer)
    hop_log.append({"hop": 0, "method": "GET", "url": gate_url,
                    "status": resp.status_code, "len": len(resp.text),
                    "set_cookie": resp.headers.get("set-cookie", "")})
    body = resp.text

    hops = 0
    while hops < _MAX_HOPS:
        # script-set cookies are authoritative on every page we land on
        for name, value in SET_COOKIE_JS.findall(body):
            cookies[name] = value.replace("\\/", "/")

        go = GO.search(body)
        if go:
            break

        action, fields = _gate_form(body)
        if not action:
            raise GateError("no gate form on page", hop=hops, status=resp.status_code,
                            url=page_url, body=_text(body))
        hops += 1
        target = _abs(page_url, action)
        resp = _request("POST", target, cookies=cookies, referer=page_url, data=fields)
        hop_log.append({"hop": hops, "method": "POST", "url": target,
                        "status": resp.status_code, "len": len(resp.text),
                        "fields": sorted(fields), "set_cookie": resp.headers.get("set-cookie", "")})
        # a hop may answer with a redirect we must walk by hand
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = _abs(target, resp.headers.get("location", ""))
            resp = _request("GET", loc, cookies=cookies, referer=target)
            hop_log.append({"hop": hops, "method": "GET", "url": loc,
                            "status": resp.status_code, "len": len(resp.text),
                            "redirected": True})
            target = loc
        body, page_url = resp.text, target
    else:
        raise GateError("gate did not emit a go token in %d hops" % _MAX_HOPS,
                        hop=hops, status=resp.status_code, url=page_url, body=_text(body))

    key, value = go.group(1), go.group(2)
    answer_url = f"{_origin(page_url)}/?{key}={value}"
    resp = _request("GET", answer_url, cookies=cookies, referer=page_url)
    hop_log.append({"hop": hops + 1, "method": "GET", "url": answer_url,
                    "status": resp.status_code, "len": len(resp.text), "answer": True})
    body = resp.text

    nxt = _REPLACE_TARGET(body)
    if not nxt:
        low = body.lower()
        if "session expired" in low:
            raise GateError(
                "gate answer = 'Session expired' (stale/replayed sid, or the key "
                "cookie was not carried)", hop=hops + 1, status=resp.status_code,
                url=answer_url, body=_text(body)[:300])
        raise GateError("answer page has no location.replace target", hop=hops + 1,
                        status=resp.status_code, url=answer_url, body=_text(body)[:300])
    return nxt


def _REPLACE_TARGET(page: str) -> str | None:
    for rx in (REPLACE, WINDOW_REPLACE):
        m = rx.search(page)
        if m:
            return m.group(1).replace("\\/", "/")
    return None


# ---------------------------------------------------------------------------
# 3. files on a movie page
# ---------------------------------------------------------------------------

SIZE_LINE = re.compile(r"\[\s*([\d.]+\s*[KMG]i?B)\s*\]", re.I)
QUALITY_RX = re.compile(r"\b(2160p|1080p|720p|480p|4k|hdr|x265|hevc|x264|10bit|remux|dovi|web-?dl|bluray)\b",
                        re.I)


@dataclass
class MovieFile:
    quality: str
    size: str
    name: str
    sid_url: str

    def as_dict(self) -> dict:
        return {"quality": self.quality, "size": self.size, "name": self.name,
                "sid_url": self.sid_url}


def files(movie_page: str, *, limit: int = 40) -> list[dict]:
    """Download buttons on a movie page, matched to their release-name info line.

    Walks text nodes in document order: a text run that contains ``[ 22.02 GB ]``
    sets the *pending* name (the last non-empty line before the bracket).  The
    next anchor whose href carries ``?sid=`` consumes it.
    """
    cookies = _new_cookies()
    resp = _request("GET", movie_page, cookies=cookies, referer="https://uhdmovies.ceo/")
    if resp.status_code != 200:
        raise GateError("movie page failed", status=resp.status_code, url=movie_page,
                        body=resp.text)
    page = resp.text

    out: list[dict] = []
    pending: dict | None = None
    prev_end = 0
    for a in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page, re.S | re.I):
        chunk = _text(page[prev_end:a.start()])
        prev_end = a.end()
        sizes = list(SIZE_LINE.finditer(chunk))
        if sizes:
            last = sizes[-1]
            head = chunk[:last.start()]
            lines = [ln.strip() for ln in head.splitlines() if ln.strip()]
            if lines:
                name = lines[-1]
                pending = {"name": name, "size": last.group(1).strip()}
        attrs, inner = a.group(1), a.group(2)
        hm = re.search(r'href="([^"]+)"', attrs)
        if not hm:
            continue
        href = htmllib.unescape(hm.group(1))
        if not SID_IN_HREF.search(href):
            continue
        is_button = "maxbutton" in attrs.lower()
        label = _text(inner).strip()
        # only the download buttons follow an info line; nav/category links do not
        if pending and (is_button or label.lower().startswith("download")):
            q = _quality_of(pending["name"]) or _quality_of(label) or "?"
            out.append(MovieFile(quality=q, size=pending["size"],
                                 name=pending["name"], sid_url=href).as_dict())
            pending = None
        if len(out) >= limit:
            break
    return out


def _quality_of(text: str) -> str:
    hits = [h.lower() for h in QUALITY_RX.findall(text or "")]
    order = ["2160p", "1080p", "720p", "480p"]
    out = []
    for tag in order:
        if tag in hits:
            out.append(tag)
    for tag in ("hdr", "dovi", "remux", "x265", "hevc", "x264", "10bit", "web-dl", "webdl", "bluray", "4k"):
        if tag in hits:
            out.append("WEB-DL" if tag.startswith("web") else tag)
    return " ".join(dict.fromkeys(out))


# ---------------------------------------------------------------------------
# 4. driveseed -> direct URL
# ---------------------------------------------------------------------------

LABELS = ("cloud download", "instant download")


def resolve(sid_url: str, *, trace=None) -> dict:
    """Gate a ``?sid=`` link, land on driveseed, return the direct file URL.

    Returns ``{"direct_url", "host", "filename", "size", "kind", "chain"}``.
    """
    chain: list[dict] = []
    landed = gate(sid_url, trace=chain)
    cookies = _new_cookies()

    # driveseed's front desk answers with a tiny JS redirect to /file/<id>
    page_url = landed
    resp = _request("GET", landed, cookies=cookies, referer="https://en.thenaukriadda.in/")
    chain.append({"hop": "driveseed/r", "url": landed, "status": resp.status_code,
                  "len": len(resp.text)})
    body = resp.text
    for _ in range(4):
        nxt = _REPLACE_TARGET(body)
        if not nxt:
            break
        dest = _abs(page_url, nxt)
        resp = _request("GET", dest, cookies=cookies, referer=page_url)
        chain.append({"hop": "driveseed", "url": dest, "status": resp.status_code,
                      "len": len(resp.text)})
        body, page_url = resp.text, dest
    if "driveseed" not in page_url and "file" not in page_url:
        raise GateError("did not land on a driveseed file page", status=resp.status_code,
                        url=page_url, body=_text(body)[:300])

    filename = _filename_of(body) or ""
    size = _size_of(body) or ""
    links = _labelled_links(body)
    chain.append({"hop": "driveseed/file", "url": page_url, "status": 200,
                  "filename": filename, "size": size,
                  "links": [l["label"] for l in links]})

    chosen = None
    for link in links:
        if link["label"].lower().startswith("cloud download"):
            chosen = dict(link, kind="cloud")
            break
    if chosen is None:
        for link in links:
            if link["label"].lower().startswith("instant download"):
                chosen = dict(link, kind="instant")
                break
    if chosen is None:
        raise GateError("no Cloud/Instant Download button on driveseed page",
                        url=page_url, body=_text(body)[:300])

    direct = _direct_from(chosen["href"], page_url)
    chain.append({"hop": chosen["kind"], "url": chosen["href"][:150],
                  "resolved": direct[:150]})
    return {"direct_url": direct, "host": urllib.parse.urlsplit(direct).netloc,
            "filename": filename, "size": size, "kind": chosen["kind"],
            "page": page_url, "chain": chain}


def _direct_from(href: str, referer: str) -> str:
    """``Instant Download`` -> video-seed hop -> decoded google video URL."""
    if "r2.dev" in href or href.split("?")[0].endswith((".mkv", ".mp4", ".zip", ".mka")):
        return href
    cookies = _new_cookies()
    resp = _request("GET", href, cookies=cookies, referer=referer)
    if resp.status_code in (301, 302, 303, 307, 308):
        loc = _abs(href, resp.headers.get("location", ""))
    elif resp.status_code == 200:
        loc = resp.url
    else:
        raise GateError("drive hop failed", status=resp.status_code, url=href,
                        body=_text(resp.text)[:300])
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)
    if "url" in q:
        return q["url"][0]
    if "googleusercontent" in loc:
        return loc
    # some buttons hand back a player shell holding the URL in the body
    m = re.search(r'[?&]url=([^"&\'\s]+)', resp.text)
    if m:
        return urllib.parse.unquote(m.group(1))
    m = re.search(r'https://video-downloads\.googleusercontent\.com/[^"\'\s<]+', resp.text)
    if m:
        return m.group(0)
    raise GateError("could not extract a direct URL from the drive hop",
                    status=resp.status_code, url=loc, body=_text(resp.text)[:300])


def _filename_of(page: str) -> str | None:
    og = re.search(r'property="og:title"\s+content="Download ([^"]+?) - [\d.]+[KMG]B"', page, re.I)
    if og:
        return htmllib.unescape(og.group(1)).strip()
    t = re.search(r"<title>(.*?)</title>", page, re.I | re.S)
    return htmllib.unescape(t.group(1)).strip() if t else None


def _size_of(page: str) -> str | None:
    m = re.search(r'property="og:title"\s+content="[^"]*?- ([\d.]+\s*[KMG]B)"', page, re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r'>\s*Size\s*</[^>]+>\s*<[^>]+>\s*([\d.]+\s*[KMG]B)', page, re.I)
    return m.group(1).strip() if m else None


def _labelled_links(page: str) -> list[dict]:
    out = []
    for m in re.finditer(r"<a\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", page, re.S | re.I):
        label = re.sub(r"\s+", " ", _text(m.group(2))).strip()
        href = htmllib.unescape(m.group(1))
        if not href.startswith("http"):
            continue
        for want in LABELS:
            if label.lower().startswith(want):
                out.append({"label": label, "href": href})
                break
    # de-dup, keep order
    seen, uniq = set(), []
    for l in out:
        if l["href"] not in seen:
            seen.add(l["href"])
            uniq.append(l)
    return uniq


# ---------------------------------------------------------------------------
# 5. byte-level proof
# ---------------------------------------------------------------------------

def verify(url: str, nbytes: int = 3 * 1024 * 1024, referer: str | None = None) -> dict:
    """Fetch the first ``nbytes`` and identify the container from magic bytes.

    Uses a Range request; if the origin ignores Range (googleusercontent does,
    it answers ``200`` with the full length) we still break early and close, so
    we never pull more than ``nbytes`` of a multi-GB file.
    """
    headers = {"User-Agent": UA, "Range": f"bytes=0-{nbytes - 1}"}
    if referer:
        headers["Referer"] = referer
    resp = cffi.get(url, headers=headers, timeout=TIMEOUT, impersonate=IMPERSONATE,
                    stream=True, allow_redirects=True)
    buf = b""
    try:
        for piece in resp.iter_content(65536):
            buf += piece
            if len(buf) >= nbytes:
                break
    finally:
        try:
            resp.close()
        except Exception:
            pass
    total = resp.headers.get("content-length")
    magic = buf[:4].hex()
    if magic == "1a45dfa3":
        container = "matroska (mkv/webm)"
    elif buf[4:8] == b"ftyp":
        container = "mp4 (ftyp at offset 4)"
    elif buf[:4] == b"RIFF":
        container = "avi/riff"
    elif buf[:3] == b"ID3" or buf[:2] == b"\xff\xfb":
        container = "mp3"
    else:
        container = "unknown"
    return {
        "status": resp.status_code,
        "content_type": resp.headers.get("content-type"),
        "content_range": resp.headers.get("content-range"),
        "content_length": total,
        "bytes_read": len(buf),
        "magic": magic,
        "container": container,
        "ok": container != "unknown" and len(buf) >= 1024,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--search", metavar="QUERY", help="print search hits")
    ap.add_argument("--files", metavar="MOVIE_URL", help="list download buttons")
    ap.add_argument("--gate", metavar="SID_URL", help="walk the gate, print landed URL")
    ap.add_argument("--resolve", metavar="SID_URL", help="gate a sid link to a direct URL")
    ap.add_argument("--query", metavar="QUERY", help="search + pick a file + resolve")
    ap.add_argument("--pick", type=int, default=0, help="which file to resolve (default 0)")
    ap.add_argument("--verify", action="store_true", help="fetch 3 MiB and check magic bytes")
    ap.add_argument("--verify-bytes", type=int, default=3 * 1024 * 1024)
    ap.add_argument("--trace", action="store_true", help="print every hop")
    a = ap.parse_args(argv)

    if cffi is None:
        print("curl_cffi is required", file=sys.stderr)
        return 2

    if a.search:
        _print(search(a.search))
        return 0

    if a.files:
        _print(files(a.files))
        return 0

    if a.gate:
        trace: list[dict] = []
        try:
            landed = gate(a.gate, trace=trace)
        except GateError as e:
            _print({"ok": False, "error": str(e), "trace": trace})
            return 1
        out = {"ok": True, "landed": landed}
        if a.trace:
            out["trace"] = trace
        _print(out)
        return 0

    sid_url = a.resolve
    if a.query:
        page = movie_url(a.query)
        fs = files(page)
        if not fs:
            _print({"ok": False, "error": "no files on " + page})
            return 1
        pick = fs[min(a.pick, len(fs) - 1)]
        print(f"# {page}\n# picking {pick['quality']} {pick['size']} {pick['name']}",
              file=sys.stderr)
        sid_url = pick["sid_url"]
    if not sid_url:
        ap.print_help()
        return 2

    try:
        res = resolve(sid_url)
    except GateError as e:
        _print({"ok": False, "error": str(e)})
        return 1

    if a.verify:
        v = verify(res["direct_url"], a.verify_bytes)
        res["verify"] = v
        res["ok"] = bool(v["ok"])
    _print(res)
    return 0 if res.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
