"""vcloud.my / vcloud.fit -> plain HTTPS file URL. No browser, no JS.

This is the stack that vegamovies + rogmovies (and most vegamovies clones) ship.
It is *not* hubcloud, so `hubcloud.py` does not apply -- but it is even simpler:
the whole "generate" step is two nested ``atob()`` calls with a static scheme.

Verified chain (live, 2026-12-13)::

    GET https://nexdrive.beer/genxfm784776520385/                      200  (48 KB)
        -> mirrors: vcloud.my/<slug>, fastdl.beer, filebee, vegadrive,
                    gofile, 1fichier, megaup, vikingfile, transfer.it
    GET https://vcloud.my/<slug>                                       200  (28 KB)
        -> <script>var url = atob(atob('<BLOB>')); ... window.location = url</script>
    BLOB --base64--> S1 --base64--> https://vcloud.my/<slug>?token=<tok>
    GET https://vcloud.my/<slug>?token=<tok>                           200  (28 KB)
        -> <a href="https://pub-<hash>.r2.dev/<key>?token=<epoch>">
    GET <r2.dev url>  Range: bytes=0-3145727                           206  3 MiB
        content-range: bytes 0-3145727/3302664546, magic 1a45dfa3 (Matroska)

The ``?token=`` in the final URL is a plain unix-epoch expiry, not a signature.

CLI::

    python scripts/vcloud.py https://vcloud.my/jhatsajtt1-a5zy --verify
    python scripts/vcloud.py --page https://nexdrive.beer/genxfm784776520385/
"""

from __future__ import annotations

import argparse
import base64
import html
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
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")

#: the double-base64 payload: atob(atob('<BLOB>'))
DOUBLE_ATOB_RE = re.compile(r"atob\(\s*atob\(\s*['\"]([A-Za-z0-9+/=]+)['\"]", re.I)
#: single atob('<BLOB>') -- seen on some skins
SINGLE_ATOB_RE = re.compile(r"atob\(\s*['\"]([A-Za-z0-9+/=]{24,})['\"]\s*\)", re.I)
#: the signed object URL on the token page.  Two shapes are live:
#:   https://pub-<32hex>.r2.dev/<key>?token=<epoch>
#:   https://<32hex>.r2.cloudflarestorage.com/hub2/<name>?X-Amz-Signature=...
R2DEV_RE = re.compile(
    r"https://pub-[0-9a-f]{32}\.r2\.dev/[^\"'\s<>]+"
    r"|https://[0-9a-f]+\.r2\.cloudflarestorage\.com/[^\"'\s<>\\)]+", re.I)
#: vcloud page slugs
VCLOUD_RE = re.compile(r"https://vcloud\.[a-z]+/[A-Za-z0-9_-]+", re.I)
#: mirror anchors on a nexdrive page
MIRROR_RE = re.compile(r'href="(https?://[^"]+)"[^>]*>', re.I)
MKV_MAGIC = b"\x1aE\xdf\xa3"

#: hosts that are mirrors of interest, in preference order.  Only `vcloud.`
#: carries the atob scheme; the rest are tried as fallbacks in order.
MIRROR_HOSTS = ("vcloud.", "vegadrive.", "filebee.", "fastdl.", "pixeldrain.")


def _rank(url: str) -> int:
    netloc = urllib.parse.urlsplit(url).netloc
    for i, k in enumerate(MIRROR_HOSTS):
        if netloc.startswith(k) or k in netloc:
            return i
    return len(MIRROR_HOSTS)


class VCloudError(RuntimeError):
    """Raised when a vcloud link does not lead to a file."""


@dataclass
class Result:
    host: str
    filename: str
    size: int | None
    direct_url: str
    page_url: str
    key: str = ""
    requires: str = "plain-http"
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "host": self.host,
            "filename": self.filename,
            "size": self.size,
            "direct_url": self.direct_url,
            "page_url": self.page_url,
            "key": self.key,
            "requires": self.requires,
            "notes": self.notes,
        }


def _session():
    if cffi is None:
        raise VCloudError("curl_cffi is required")
    s = cffi.Session(impersonate="chrome")
    s.headers.update({"User-Agent": UA,
                      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                      "Accept-Language": "en-US,en;q=0.9"})
    return s


def _get(session, url, *, timeout=40, verify=True):
    r = session.get(url, timeout=timeout, allow_redirects=True)
    if verify and r.status_code >= 400:
        raise VCloudError(f"GET {url} -> {r.status_code}")
    return r


def decode_blobs(body: str) -> list[str]:
    """Return every URL that is hidden behind nested ``atob()`` on a page."""
    out = []
    for blob in DOUBLE_ATOB_RE.findall(body):
        try:
            s1 = base64.b64decode(blob + "=" * (-len(blob) % 4)).decode("latin1")
            s2 = base64.b64decode(s1 + "=" * (-len(s1) % 4)).decode("utf-8", "replace")
            if s2.startswith("http"):
                out.append(s2)
        except Exception:
            continue
    if out:
        return list(dict.fromkeys(out))
    for blob in SINGLE_ATOB_RE.findall(body):
        try:
            s1 = base64.b64decode(blob + "=" * (-len(blob) % 4)).decode("utf-8", "replace")
            if s1.startswith("http"):
                out.append(s1)
        except Exception:
            continue
    return list(dict.fromkeys(out))


def _title_of(body: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def _probe(session, url: str) -> tuple[int | None, bytes, int]:
    """One 3 MiB range GET, early break. Returns (total, head, nread)."""
    r = session.get(url, headers={"Range": "bytes=0-3355443"}, timeout=120, stream=True)
    total = None
    cr = r.headers.get("content-range") or ""
    m = re.search(r"/(\d+)$", cr)
    if m:
        total = int(m.group(1))
    elif r.headers.get("content-length"):
        total = int(r.headers["content-length"])
    head, n = b"", 0
    for chunk in r.iter_content(65536):
        if not chunk:
            continue
        if len(head) < 4096:
            head += chunk[:4096 - len(head)]
        n += len(chunk)
        if n >= 3 * 1024 * 1024:
            break
    r.close()
    return total, head, n


def _finish(session, page_url, direct, *, verify=True, host="vcloud",
            title: str = "") -> Result:
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(direct).query)
    disp = " ".join(q.get("response-content-disposition", []))
    m = re.search(r'filename="?([^";]+)"?', disp)
    filename = urllib.parse.unquote(m.group(1)) if m else direct.split("?")[0].rsplit("/", 1)[-1]
    # an opaque object key carries no human name; the page <title> usually does
    if not re.search(r"\.(mkv|mp4|avi|srt|mka)$", filename, re.I):
        if title and re.search(r"\.(mkv|mp4|avi|srt|mka)$", title.strip(), re.I):
            filename = html.unescape(title.strip())
    # keys and disposition values arrive percent-encoded on some hosts
    filename = urllib.parse.unquote(filename).strip()
    size, notes = None, []
    if verify:
        size, head, n = _probe(session, direct)
        if head.lstrip()[:15].lower().startswith(b"<!doctype html"):
            raise VCloudError("signed URL returned HTML, not a file")
        if head.startswith(MKV_MAGIC):
            notes.append("verified: Matroska magic")
        elif b"ftyp" in head[:64]:
            notes.append("verified: MP4 ftyp")
        else:
            notes.append(f"unverified magic {head[:8]!r}")
        notes.append(f"read {n} bytes")
    return Result(host=host, filename=filename, size=size, direct_url=direct,
                  page_url=page_url, key=direct.split("?")[0].rsplit("/", 1)[-1], notes=notes)


def resolve(url: str, *, session=None, verify: bool = True) -> Result:
    """Walk a ``vcloud.<tld>/<slug>`` page to a signed ``r2.dev`` file URL.

    Also accepts a ``nexdrive``-style wrapper page: every mirror on it is tried
    in :data:`MIRROR_HOSTS` order until one yields a file.
    """
    s = session or _session()
    page_url = url
    if "vcloud." not in urllib.parse.urlsplit(url).netloc:
        body = _get(s, url).text
        # a wrapper may already carry the bytes (direct r2 or a tokened page)
        direct = R2DEV_RE.findall(body)
        if direct:
            return _finish(s, url, html.unescape(direct[0]), verify=verify,
                           title=_title_of(body))
        mirrors = sorted({html.unescape(x) for x in MIRROR_RE.findall(body)
                          if any(k in x for k in MIRROR_HOSTS)}, key=_rank)
        if not mirrors:
            raise VCloudError(f"{url}: no vcloud mirror on the page")
        last = None
        for cand in mirrors:
            try:
                return resolve(cand, session=s, verify=verify)
            except VCloudError as exc:
                last = exc
                continue
        raise VCloudError(f"{url}: every mirror failed; last was {last}")
    return _resolve_vcloud_page(s, url, verify=verify)


def _resolve_vcloud_page(s, url: str, *, verify: bool) -> Result:
    body = _get(s, url).text
    if R2DEV_RE.search(body) and "atob" not in body:
        return _finish(s, url, html.unescape(R2DEV_RE.search(body).group(0)), verify=verify,
                   title=_title_of(body))

    decoded = [u for u in decode_blobs(body) if "token=" in u]
    if not decoded:
        # already-tokened page, or a direct object URL
        direct = R2DEV_RE.findall(body)
        if direct:
            return _finish(s, url, html.unescape(direct[0]), verify=verify,
                           title=_title_of(body))
        raise VCloudError(f"{url}: no atob blob and no signed URL")

    tok_page = _get(s, decoded[0]).text
    direct = R2DEV_RE.findall(tok_page)
    if not direct:
        pd = re.findall(r"https://pixeldrain\.(?:dev|com)/[uUlL]/[A-Za-z0-9]+", tok_page)
        if pd:
            return Result(host="pixeldrain", filename="", size=None,
                          direct_url=pd[0], page_url=decoded[0],
                          notes=["vcloud served pixeldrain, not r2"])
        raise VCloudError(f"{url}: token page had no signed URL ({len(tok_page)} bytes)")
    return _finish(s, decoded[0], html.unescape(direct[0]), verify=verify,
                   title=_title_of(tok_page))


def resolve_mirrors(page_url: str, *, session=None) -> list[dict]:
    """All mirrors on a nexdrive/wrapper page, with their host names."""
    s = session or _session()
    body = _get(s, page_url).text
    out = []
    for h in dict.fromkeys(html.unescape(x) for x in MIRROR_RE.findall(body)):
        netloc = urllib.parse.urlsplit(h).netloc
        if netloc and not any(b in netloc for b in ("google", "gstatic", "gmpg", "imdb",
                                                    "cloudflare", "jsdelivr", "fontawesome")):
            out.append({"url": h, "host": netloc})
    return out


# --------------------------------------------------------------------------
# The "nexdrive skin" shared by vegamovies / rogmovies / their whole family.
# A film page lists quality buttons whose href is nexdrive.<tld>/genxfm<ID>/.
# --------------------------------------------------------------------------

#: a nexdrive button on a film page
NEXDRIVE_BTN_RE = re.compile(r'href="(https://nexdrive\.[a-z]+/genxfm[A-Za-z0-9]+/)"', re.I)
#: "[3.1GB]", "[400MB]", "[1GB/E]" (per-episode) -- optional trailing qualifier
SIZE_TAG_RE = re.compile(r"\[(\d+(?:\.\d+)?)\s*([MG]B)\s*(?:/?E)?\]", re.I)
QUALITY_TAG_RE = re.compile(r"\b(2160p|1440p|1080p|720p|480p|360p)\b", re.I)


def film_buttons(page_url: str, *, session=None) -> list[dict]:
    """Every download quality button on a nexdrive-skinned film page."""
    s = session or _session()
    body = _get(s, page_url).text
    out, seen = [], set()
    for m in NEXDRIVE_BTN_RE.finditer(body):
        url = m.group(1)
        if url in seen:
            continue
        seen.add(url)
        seg = body[max(0, m.start() - 900):m.start()]
        q = QUALITY_TAG_RE.findall(seg)
        sz = SIZE_TAG_RE.findall(seg)
        n, unit = sz[-1] if sz else ("", "")
        size = int(float(n) * (1 << 20 if unit.upper() == "MB" else 1 << 30)) if n else None
        label = re.sub(r"<[^>]+>", " ", seg[-300:])
        out.append({"quality": (q[-1] if q else "").lower(), "size": size,
                    "wrapper": url, "label": re.sub(r"\s+", " ", label).strip()[-90:]})
    return out


def wp_search(base: str, query: str, *, limit: int = 10, session=None) -> list[dict]:
    """WordPress ``/wp-json/wp/v2/posts?search=`` -- works on some hosts only."""
    s = session or _session()
    r = s.get(base.rstrip("/") + "/wp-json/wp/v2/posts",
              params={"search": query, "per_page": limit,
                      "_fields": "id,title,link,date"}, timeout=30)
    if r.status_code != 200:
        raise VCloudError(f"wp search {base} -> {r.status_code}")
    out = []
    for p in r.json():
        out.append({"title": re.sub(r"&#?\w+;", "", p["title"]["rendered"]),
                    "date": p.get("date", ""), "url": p["link"]})
    return out


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="vcloud -> direct HTTPS link")
    ap.add_argument("url", nargs="?")
    ap.add_argument("--page", help="a film page: list every mirror found on it")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.page:
        for m in resolve_mirrors(a.page):
            print(f"{m['host']:28} {m['url']}")
        return 0
    if not a.url:
        ap.error("give a URL or --page")
    try:
        res = resolve(a.url, verify=a.verify)
    except VCloudError as e:
        print(f"FAIL {e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(res.as_dict(), ensure_ascii=False))
    else:
        gb = f"{res.size/1073741824:.2f} GiB" if res.size else "?"
        print(f"{res.host:11} {gb:>10}  {res.filename[:70]}")
        print(f"            {res.direct_url.split('?')[0]}")
        if res.notes:
            print(f"            {'; '.join(res.notes)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
