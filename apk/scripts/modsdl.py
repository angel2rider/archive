"""5play.org and androeed.io -> direct APK URLs.

Both are server-rendered, cookie-free pages.  Two requests per app:

5play.org (robots.txt is 404 -> no rules)
-----------------------------------------
    GET https://5play.org/en/<id>-<slug>.html                  200
        -> <a href="/en/download/<id>-<slug>.html">Download</a>
    GET https://5play.org/en/download/<id>-<slug>.html         200
        -> href="https://<hash>.r2.cloudflarestorage.com/5play/files/
                 <YYYY-MM>/<name>.apk?X-Amz-..."                (presigned R2)
        or href="https://s1.5playdisk.com/<hash>:<YYYYMMDDHH>/files/<name>.apk"

    The countdown is a visual gate (data-wait/data-timer); the href is already
    in the static HTML.  The 5playdisk path embeds an hour stamp, so download
    right after resolving.  GET Range -> 206, application/vnd.android.package-archive.

androeed.io (robots allows everything except /login, /pm, /user, /search,
/favorites, /lite)
------------------
    GET https://androeed.io/app/<slug>-<id>                    200
        -> <a href="/download?id=<code>">Download</a>
    GET https://androeed.io/download?id=<code>                 200
        -> href="https://p.androeed.io/dl?t=<base64>"

    The token decodes to "https://dl.androeed.io/files/<date>/<name>.apk|
    <expiry>|<binary signature>".  p.androeed.io answers 200 with the APK
    itself (Accept-Ranges: bytes, Range -> 206), no redirect.

Discovery
---------
5play:   /en/android/apps/page/N/           24 apps per page
androeed: /sitemap-apps-<n>.xml             19,988 + 2,145 app URLs
          (ordered newest first; the archiver takes 250 per "page")
"""
from __future__ import annotations

import base64
import html as htmllib
import re
from urllib.parse import unquote, urlparse

import apkdl

class EmptyApp(RuntimeError):
    """The listing exists but has no downloadable files (e.g. Files: 0)."""


FIVEPLAY = "https://5play.org"
ANDROEED = "https://androeed.io"
ANDROEED_PER_SHARD = 250
FILE_EXT = ("apk", "apks", "xapk", "zip")


def _absolute(base: str, href: str) -> str:
    href = href.replace("&amp;", "&")
    if href.startswith("http"):
        return href
    return base.rstrip("/") + "/" + href.lstrip("/")


def _filename(url: str) -> str:
    path = urlparse(url).path
    name = unquote(path.rsplit("/", 1)[-1])
    return name or "file.apk"


# --------------------------------------------------------------------------
# 5play.org
# --------------------------------------------------------------------------
def listing_5play(page: int) -> list[str]:
    path = "/en/android/apps/" if page <= 1 else f"/en/android/apps/page/{page}/"
    html = apkdl.fetch(FIVEPLAY + path)
    out, seen = [], set()
    for m in re.finditer(r'href="(?:https://5play\.org)?(/en/\d+-[^"#]+\.html)"', html):
        href = m.group(1)
        if "/download/" in href or href in seen:
            continue
        seen.add(href)
        out.append(FIVEPLAY + href)
    return out


def files_5play(app_url: str) -> list[dict]:
    html = apkdl.fetch(app_url)
    pages, seen = [], set()
    for m in re.finditer(r'href="((?:https://5play\.org)?/en/download/\d+-[^"#]+\.html)"', html):
        href = _absolute(FIVEPLAY, m.group(1))
        if href in seen:
            continue
        seen.add(href)
        pages.append(href)
    if not pages:
        raise apkdl.FetchError(f"5play: no download page on {app_url}")
    download_url = pages[0]
    html = apkdl.fetch(download_url, referer=app_url)
    urls = []
    for m in re.finditer(r'href="(https://[^"]+\.(?:apk|apks|xapk|zip)(?:\?[^"]*)?)"', html):
        urls.append(m.group(1).replace("&amp;", "&"))
    if not urls:
        raise apkdl.FetchError(f"5play: no file link on {download_url}")
    url = urls[0]
    return [{"label": _filename(url), "url": url, "referer": download_url,
             "filetype": _filename(url).rsplit(".", 1)[-1][:6].lower(),
             "size_hint": None}]


# --------------------------------------------------------------------------
# androeed.io
# --------------------------------------------------------------------------
def listing_androeed(pages: int) -> list[str]:
    want = max(1, pages) * ANDROEED_PER_SHARD
    out, seen = [], set()
    for shard in (1, 2):
        if len(out) >= want:
            break
        try:
            xml = apkdl.fetch(f"{ANDROEED}/sitemap-apps-{shard}.xml")
        except apkdl.FetchError:
            continue
        for url in re.findall(r"<loc>([^<]+)</loc>", xml):
            if not url.startswith(ANDROEED + "/app/") or url in seen:
                continue
            seen.add(url)
            out.append(url)
            if len(out) >= want:
                break
    return out


def _androeed_token(token_url: str) -> str:
    tail = htmllib.unescape(token_url.split("t=", 1)[-1]).split("&", 1)[0]
    m = re.match(r"[A-Za-z0-9_\-+/=]+", unquote(tail))
    return m.group(0) if m else ""


def _androeed_filename(token_url: str) -> str:
    raw_token = _androeed_token(token_url)
    try:
        raw = base64.b64decode(raw_token + "=" * (-len(raw_token) % 4))
        m = re.search(rb"https://[^|]+\.(?:apk|apks|xapk|zip)", raw)
        if m:
            return _filename(m.group(0).decode("utf-8", "replace"))
        print(f"  androeed: no filename in token ({raw[:60]!r})", flush=True)
    except Exception as e:
        print(f"  androeed: token decode failed: {type(e).__name__}: {e} "
              f"(len={len(raw_token)}, token={raw_token[-48:]!r})", flush=True)
    return "file.apk"


def files_androeed(app_url: str) -> list[dict]:
    html = apkdl.fetch(app_url)
    m = re.search(r'href="((?:https://androeed\.io)?/download\?id=[^"#]+)"', html)
    if not m:
        raise EmptyApp(f"androeed: no files on {app_url}")
    download_url = _absolute(ANDROEED, m.group(1))
    html = apkdl.fetch(download_url, referer=app_url)
    m = re.search(r'href="(https://p\.androeed\.io/dl\?t=[^"]+)"', html)
    if not m:
        m = re.search(r'(https://dl\.androeed\.io/files/[^"\s<]+)', html)
    if not m:
        raise EmptyApp(f"androeed: no file link on {download_url}")
    url = m.group(1).replace("&amp;", "&")
    name = _androeed_filename(url)
    return [{"label": name, "url": url, "referer": download_url,
             "filetype": name.rsplit(".", 1)[-1][:6].lower(),
             "size_hint": None}]


RESOLVERS = {"5play": files_5play, "androeed": files_androeed}
