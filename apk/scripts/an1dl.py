"""an1.com (Android1) -> direct APK URL. No browser, no JS, no cookies.

an1.com never puts the APK on the article page.  The chain is two static HTML
pages, both of which are plain server-rendered PHP with no token, no captcha and
no cookie handshake::

    GET https://an1.com/<id>-<slug>.html                       200  (~47 KB)
        -> <a class="download_line green" href="/file_<id>-dw.html">Download ...</a>
           plus itemprop metadata (version, size, OS, developer, updated)

    GET https://an1.com/file_<id>-dw.html                      200  (~19 KB)
        -> <a id="pre_download" href="https://files.an1.co/<name>_<ver>-an1.com.apk">
           (~2 KB of countdown JS also sits there, but the href is in the static
            HTML -- the "wait 5 seconds" gate is cosmetic, never enforced)

    HEAD https://files.an1.co/<name>_<ver>-an1.com.apk         200
        content-type: application/vnd.android.package-archive
        accept-ranges: bytes    (resumable, served via Cloudflare)

The file hostname is NOT stable.  Live sample (42 posts, Dec 2026)::

    files.an1.net  35    files.an1.co  4    file.an1.co  2   (note: singular)
    files1.play-fun-games.com  1   <- white-label CDN, 302s to /apk/<md5>

so the resolver reads the ``<a id="pre_download">`` anchor instead of regexing a
host list, and follows redirects.  Filenames are also free-form
(``frostborn_1.61.30.112414-an1.com.apk``, ``sniper-3d-mod_7.20.0-an1.com.apk``),
so there is no "guess the URL from the title" shortcut -- the dw page is required.

Every dw page also advertises the site's own store app
(``https://files.an1.net/an1store.apk``); it is filtered out of results.

Discovery endpoints used for bulk work::

    /games/ /programmy/ and their subcategories, paginated as /games/page/N/
    ?story=<q>&do=search&subaction=search     (works, but robots-disallowed:
                                               keep --rate conservative)

Older versions
--------------
A post carries exactly **one** download line and **one** file -- verified across
60 posts: no version selector, no mirror list, no APK+OBB bundle (`file_<id>-dw2`,
`-obb`, `-cache` all return a soft 200 with no real link).  When the app updates,
the `-dw` page is repointed at a new filename and the old build is dropped from
the index.  So "another version" is never a variant of this URL; it is either

* **another post** -- a separately published build or MOD type with its own post
  id and its own `-dw` page (the site also carries legacy duplicate posts, e.g.
  ``4683-subway-surfers-mod-apk-8``).  ``--variants`` looks for these; or
* **a snapshot of the same post** -- the Wayback Machine has crawled
  ``/file_<id>-dw.html`` since 2022, and those snapshots preserve the *old*
  filenames.  Whether the file still exists is a separate question (see below).

``--versions`` reconstructs that history: CDX -> snapshot -> old APK URL -> HEAD.
Retention is *not* a clean window and varies per file (CapCut post 7029, Dec 2026)::

    7.1.0  (2022-11)  404   purged
    8.5.0  (2023-06)  404   purged
    9.2.0  (2023-09)  404   purged
    14.9.0 (2025-08)  200   305.0 MB
    15.0.0 (2025-08)  200   310.6 MB
    17.0.0 (2026-03)  200   283.3 MB
    20.6.0 live       200   316.6 MB

...yet Minecraft post 7361 is fully purged back to 1.21.20 (2024-08), including
a 1.21.130 build from 2025-11.  So treat every archived URL as "check, never
assume": the tool HEADs each one on both hosts.  Roughly: builds from the last
year are usually still up, anything older usually is not, and only third-party
mirrors will have those.

Site search: how it behaves (all measured)
------------------------------------------------
``?story=<q>&do=search&subaction=search`` is a DLE full-text index over post
title + developer + description body.  Verified behaviour::

  * AND across all tokens with word-prefix matching  ("capcu", "minecraf" work)
  * description text IS indexed  ("platformers" -> Blockman Go, whose body
    mentions the word; "minecraft" -> clones like Blockman Go)
  * surprise: the "Found N apps" counter is wrong ~1 in 20 times and the list is
    HARD-CAPPED at 10 results with NO pagination (search_start/result_from are
    ignored; page 2 returns zero items) -- "Found 50 apps" means you can only
    ever see the first 10)
  * any version number in the query kills AND-matching: "Angry Birds Classic
    8.0.3" -> 0 hits, while "8.0.3" alone -> 1 hit; strip versions before
    searching and re-apply them as a filter on the resolved page

Measured accuracy against 56 known posts (id + full title incl. version)::

  site search, title as typed              73%   (every miss had a version token)
  site search, bare app name               100% found, 95% at rank 1
  find() pipeline (normalize->rank->resolve) 100% correct app, incl. version

find() therefore re-implements the query properly: versions and MOD tags are
stripped, words are deduped ("VPN – VPN"), the query escalates by dropping
trailing words until hits appear, hits are ranked by title similarity, and the
top candidates are resolved so a version number in your query can pick the right
post when the site holds duplicates (ES File Explorer ships as both 2898 and
2570).

Sibling posts
-------------
an1 does not keep parallel "MOD / original / MOD-menu" posts for the same app in
any case tested (`--variants` sweeps site search for one and says so plainly); the
MOD type lives in the post title and in the tags ``/tags/mods/``, ``/tags/Full/``,
``/tags/Paid/``, ``/tags/Patched/``, ``/tags/Premium/``.  So when a user asks for
"another version of X", the honest answer is: same post + ``--versions`` for
history, or a different app.

CLI::

    python3 scripts/an1dl.py https://an1.com/7029-capcut-video-editors-apk.html
    python3 scripts/an1dl.py 5778                 # bare post id
    python3 scripts/an1dl.py frostborn            # search, resolve first hit
    python3 scripts/an1dl.py --search capcut      # list hits only
    python3 scripts/an1dl.py --list games/action --pages 1-3 --json out.json
    python3 scripts/an1dl.py 7029 --verify --download downloads/
    python3 scripts/an1dl.py --versions 7029        # every build an1 ever published
    python3 scripts/an1dl.py --variants 7361        # sibling posts for the same app
"""

from __future__ import annotations

import argparse
import gzip
import html as htmllib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin
from urllib.request import Request, urlopen

BASE = "https://an1.com"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# Host-agnostic: an1 serves files from files.an1.net / files.an1.co / file.an1.co
# and, for some apps, a white-label CDN (files1.play-fun-games.com) that 302s to
# an opaque hashed path.  Only the path shape is stable, so match any host.
FILE_RE = re.compile(r"https?://[^\"'\s<>]+?\.(?:apk|zip|obb|xapk|rar|7z)", re.I)
STORE_APK = re.compile(r"/an1store\.apk$", re.I)
AD_HOSTS = ("ldplayer.net", "ey43.com", "play.google.com")
# The download button itself: authoritative, present even when the href points
# at a host that no filename regex would predict.
PRE_DL_RE = re.compile(r'<a[^>]+id="pre_download"[^>]+href="([^"]+)"')
APP_HREF = re.compile(r'https://an1\.com/(\d+)-[a-z0-9][a-z0-9\-]*\.html')
DW_HREF = re.compile(r'/file_(\d+)-dw\.html')


class FetchError(RuntimeError):
    pass


def fetch(url: str, referer: str | None = None, timeout: int = 30, tries: int = 3) -> str:
    """GET a page as text, handling gzip/deflate and transient failures."""
    last: Exception | None = None
    for attempt in range(tries):
        req = Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "en-US,en;q=0.9",
            **({"Referer": referer} if referer else {}),
        })
        try:
            with urlopen(req, timeout=timeout) as r:
                raw = r.read()
                enc = (r.headers.get("Content-Encoding") or "").lower()
            if enc == "gzip":
                raw = gzip.decompress(raw)
            elif enc == "deflate":
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
            return raw.decode("utf-8", "replace")
        except (HTTPError, URLError, TimeoutError, OSError) as e:
            last = e
            if isinstance(e, HTTPError) and e.code in (403, 404, 410):
                raise FetchError(f"{url} -> HTTP {e.code}") from e
            time.sleep(1.2 * (attempt + 1))
    raise FetchError(f"{url} failed after {tries} tries: {last}")


def head_info(url: str, timeout: int = 30) -> dict:
    """Verify a file URL: status, byte length, MIME, resumability, last-modified."""
    last: int | None = None
    for method, hdrs in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        try:
            req = Request(url, method=method, headers={"User-Agent": UA, **hdrs})
            with urlopen(req, timeout=timeout) as r:
                h = r.headers
                info = {
                    "status": r.status,
                    "bytes": int(h.get("Content-Length") or 0),
                    "type": h.get("Content-Type"),
                    "resumable": (h.get("Accept-Ranges") or "").lower() == "bytes",
                    "modified": h.get("Last-Modified"),
                }
                if method == "GET":
                    r.read(1)  # don't pull the whole file
            return info
        except HTTPError as e:
            last = e.code
            continue
        except (URLError, TimeoutError, OSError):
            continue
    return {"status": last, "error": "unreachable" if last is None else f"HTTP {last}"}


def _meta(html: str, pattern: str, group: int = 1, flags: int = re.S) -> str | None:
    m = re.search(pattern, html, flags)
    return htmllib.unescape(re.sub(r"\s+", " ", m.group(group)).strip()) if m else None


@dataclass
class Release:
    source: str                       # article URL
    post_id: int | None = None
    title: str | None = None
    version: str | None = None
    size: str | None = None
    os: str | None = None
    developer: str | None = None
    updated: str | None = None
    category: str | None = None
    rating: str | None = None
    dw_page: str | None = None
    files: list[dict] = field(default_factory=list)

    @property
    def url(self) -> str | None:
        return self.files[0]["url"] if self.files else None


def parse_article(html: str, source: str) -> Release:
    rel = Release(source=source)
    canonical = _meta(html, r'<link rel="canonical" href="([^"]+)"')
    if canonical:
        rel.source = canonical
    m = re.search(r'an1\.com/(\d+)-', html)
    rel.post_id = int(m.group(1)) if m else None
    rel.title = (_meta(html, r'<h1[^>]*>(.*?)</h1>')
                 or _meta(html, r'<meta property="og:title" content="([^"]+)"'))
    if rel.title:
        rel.title = re.sub(r'^(Download|Скачать)\s+', '', rel.title)
        rel.title = re.sub(r'\s+(?:free on android|APK for android|for android).*$', '', rel.title, flags=re.I).strip()
    rel.version = _meta(html, r'itemprop="softwareVersion">([^<]+)')
    rel.size = _meta(html, r'itemprop="fileSize">([^<]+)')
    rel.os = _meta(html, r'itemprop="operatingSystem" content="([^"]+)"')
    rel.developer = _meta(html, r'itemprop="publisher"[^>]*>\s*<span itemprop="name">([^<]+)')
    rel.updated = _meta(html, r'itemprop="datePublished" datetime="([^"]+)"')
    rel.rating = _meta(html, r'itemprop="ratingValue">([^<]+)')
    crumb = re.findall(r'<li itemprop="itemListElement"[^>]*>\s*<a href="([^"]+)"[^>]*>\s*<span itemprop="name">([^<]+)', html)
    if crumb:
        rel.category = " / ".join(n for _, n in crumb[1:]) or None
    dw = DW_HREF.search(html)
    rel.dw_page = urljoin(BASE, dw.group(0)) if dw else None
    rel.files = [{"url": u, "source": "inline"} for u in sorted(set(FILE_RE.findall(html)))
                 if not STORE_APK.search(u)]
    return rel


def parse_dw_page(html: str) -> list[str]:
    """Pull the real file link(s) out of the intermediate download page.

    ``<a id="pre_download">`` is the download button and is tried first; any
    other .apk/.zip href is a fallback (older page revisions, mirror links).
    """
    urls: list[str] = []
    m = PRE_DL_RE.search(html)
    if m and not STORE_APK.search(m.group(1)) and not any(a in m.group(1) for a in AD_HOSTS):
        urls.append(htmllib.unescape(m.group(1)))
    for u in FILE_RE.findall(html):
        u = htmllib.unescape(u)
        if STORE_APK.search(u) or any(a in u for a in AD_HOSTS):
            continue
        if u not in urls:
            urls.append(u)
    return urls


def resolve(target: str, verify: bool = False) -> Release:
    """Article URL / post id / search term -> Release with direct file URLs."""
    if re.fullmatch(r"\d+", target):
        # /<id>-<slug>.html 301-redirects to the canonical slug, so a dummy slug
        # is enough to turn a bare post id into the real page.
        url = f"{BASE}/{target}-x.html"
    elif target.startswith("http"):
        url = target
    elif re.fullmatch(r"file_\d+-dw\.html", target):
        url = f"{BASE}/{target}"
    else:
        hits = search(target, limit=1)
        if not hits:
            raise FetchError(f"no search hit for {target!r}")
        url = hits[0]
    html = fetch(url)
    if "file_" in url and "-dw.html" in url:
        files = parse_dw_page(html)
        rel = Release(source=url, files=[{"url": u, "source": "dw"} for u in files])
    else:
        rel = parse_article(html, url)
        if not rel.files and rel.dw_page:
            dw = fetch(rel.dw_page, referer=url)
            rel.files = [{"url": u, "source": "dw"} for u in parse_dw_page(dw)]
    for f in rel.files:
        f["host"] = re.match(r"https://([^/]+)/", f["url"]).group(1)
        f["filename"] = f["url"].rsplit("/", 1)[-1]
        if verify:
            f.update(head_info(f["url"]))
    return rel


SEARCH_ITEM_RE = re.compile(
    r'<div class="name"><a href="(https://an1\.com/(\d+)-[^"]+\.html)" title="([^"]*)">', re.S)
VER_TOKEN = re.compile(r"\b\d+(?:[._]\d+)+[a-z]*\b|\bv?\d+\.\d+\b", re.I)


def _raw_search(query: str) -> str:
    return fetch(f"{BASE}/?story={quote(query)}&do=search&subaction=search")


def search_items(query: str) -> dict:
    """Structured search: [{id, url, title}] plus the site's (unreliable) count."""
    html = _raw_search(query)
    items, seen = [], set()
    for m in SEARCH_ITEM_RE.finditer(html):
        url, pid, title = m.group(1), int(m.group(2)), htmllib.unescape(m.group(3))
        if pid in seen:
            continue
        seen.add(pid)
        items.append({"id": pid, "url": url, "title": title})
    cnt = re.search(r"Found (\d+) apps", html)
    return {"items": items, "count": int(cnt.group(1)) if cnt else None}


def normalize_query(q: str) -> str:
    """Queries must not carry version numbers or punctuation.

    The index is AND-all-tokens with word-prefix matching: appending "8.0.3" to
    "Angry Birds Classic" turns 4 hits into 0, so versions are stripped here and
    re-applied as a *filter* on the resolved page instead.
    """
    q = VER_TOKEN.sub(" ", q)
    q = re.sub(MOD_WORDS, " ", q, flags=re.I)
    q = re.sub(r"[^\w\s]+", " ", q)
    words, out = q.split(), []          # "VPN – VPN" -> "vpn vpn" -> "vpn"
    for w in words:
        if not out or out[-1].lower() != w.lower():
            out.append(w)
    return " ".join(dict.fromkeys(out))


def _score(q: str, title: str) -> float:
    """0..1 similarity of a query to a result title (prefix-aware, order-free)."""
    qt = _norm(q).split()
    tt = _norm(title).split()
    if not qt or not tt:
        return 0.0
    if " ".join(qt) == " ".join(tt):
        return 1.0
    hit = 0.0
    for w in qt:
        if w in tt:
            hit += 1.0
        elif any(t.startswith(w) for t in tt):   # "minecraf" -> minecraft
            hit += 0.7
    score = hit / len(qt)
    if " ".join(tt).startswith(" ".join(qt)):
        score += 0.1                    # prefix, but never a perfect 1.0
    return min(score, 0.99)


def find(query: str, limit: int = 10) -> tuple[list[dict], dict]:
    """Search by app name and rank locally; escalates by dropping trailing words.

    Returns (ranked items with scores, debug info about what was actually asked).
    """
    attempts, info = [], {"normalized": normalize_query(query), "used": None, "count": None}
    words = info["normalized"].split()
    for n in range(len(words), 0, -1):
        attempts.append(" ".join(words[:n]))
        if n == 1:
            break
    last: dict = {"items": [], "count": None}
    for q in dict.fromkeys(attempts):
        if not q:
            continue
        last = search_items(q)
        info["used"], info["count"] = q, last["count"]
        if last["items"]:
            break
        time.sleep(0.5)
    # score first; ties go to the shorter (more exact) title, so
    # "Subway Surfers" beats "Subway Surfers City"
    # score first; near-ties (same 0.1 bucket) go to the newer post id, because
    # an1 keeps legacy duplicates of the same app (ES File Explorer: 2898 vs 2570)
    ranked = sorted(last["items"],
                    key=lambda it: (round(_score(info["normalized"], it["title"]), 1),
                                    -len(_norm(it["title"]).split()), it["id"]), reverse=True)
    for it in ranked:
        it["score"] = round(_score(info["normalized"], it["title"]), 3)
    return ranked[:limit], info


def listing(cat: str, pages: range) -> list[str]:
    out: list[str] = []
    for p in pages:
        url = f"{BASE}/{cat.strip('/')}/" if p == 1 else f"{BASE}/{cat.strip('/')}/page/{p}/"
        try:
            html = fetch(url)
        except FetchError:
            break
        for m in APP_HREF.finditer(html):
            u = m.group(0)
            if u not in out:
                out.append(u)
        time.sleep(0.4)
    return out


WAYBACK_CDX = "https://web.archive.org/cdx/search/cdx"
FILE_HOST_RE = re.compile(r"https://(files\.an1\.\w+)/")
HOSTS = ("files.an1.net", "files.an1.co")


def _cdx_snapshots(dw_url: str, limit: int = 60) -> list[str]:
    """List Wayback snapshot timestamps for a dw page, oldest first."""
    q = (f"{WAYBACK_CDX}?url={dw_url.split('://', 1)[-1]}&output=json&fl=timestamp"
         f"&collapse=digest&filter=statuscode:200&limit={limit}")
    try:
        rows = json.loads(fetch(q, timeout=60))
    except (FetchError, ValueError):
        return []
    return [r[0] for r in rows[1:]] if rows else []


def _head_any_host(url: str) -> dict:
    """HEAD a file URL, retrying the other an1 CDN hosts (files drift between them)."""
    cands = [url]
    if "an1." in url:                       # archived link -> try both live hosts
        cands += [FILE_HOST_RE.sub(f"https://{h}/", url) for h in HOSTS]
    last = {"status": None, "error": "unreachable", "url": url}
    for cand in dict.fromkeys(cands):
        info = head_info(cand, timeout=25)
        info["url"] = cand
        if info.get("status") == 200:
            return info
        last = info
    return last


def _parse_snapshot(ts: str, dw_url: str) -> dict | None:
    try:
        h = fetch(f"https://web.archive.org/web/{ts}id_/{dw_url}", timeout=60)
    except FetchError:
        return None
    files = parse_dw_page(h)
    if not files:
        return None
    title = _meta(h, r"<title>\s*(.*?)\s*</title>") or ""
    vm = re.search(r"(\S+)\.apk download page", title)   # "... 9.2.0.apk download page"
    ver = vm.group(1) if vm else None
    return {"snapshot": ts, "version": (ver or "").strip() or None,
            "title": title, "file": files[0]}


def version_history(rel: Release, verify: bool = True) -> tuple[list[dict], list[str]]:
    """Every published build of this post, newest first, with live/dead status.

    Live version first, then Wayback snapshots of ``/file_<id>-dw.html`` (which
    keep the filename of whatever build was current when they were crawled).
    """
    if not rel.post_id:
        return [], []
    rows: list[dict] = []
    if rel.files:
        rows.append({"snapshot": "live", "version": rel.version,
                     "url": rel.files[0]["url"], "host": rel.files[0]["host"],
                     "filename": rel.files[0]["filename"]})

    dw = rel.dw_page or f"{BASE}/file_{rel.post_id}-dw.html"
    snaps = _cdx_snapshots(dw)
    parsed: list[dict] = []
    skipped: list[str] = []
    # Sequential on purpose: web.archive.org rate-limits parallel crawls (429),
    # which silently truncated the history when this ran in a thread pool.
    for ts in snaps:
        r = _parse_snapshot(ts, dw)
        if r:
            parsed.append(r)
        else:
            skipped.append(ts)
        time.sleep(0.6)

    seen = {r["filename"] for r in rows if r.get("filename")}
    for r in sorted(parsed, key=lambda x: x["snapshot"]):
        fn = r["file"].rsplit("/", 1)[-1]
        if fn in seen:
            continue
        seen.add(fn)
        rows.append({"snapshot": r["snapshot"], "version": r["version"],
                     "url": r["file"], "filename": fn,
                     "host": FILE_HOST_RE.match(r["file"]).group(1)})

    def sort_key(r: dict) -> tuple:
        v = tuple(int(x) for x in re.findall(r"\d+", r["version"] or "")[:4]) or (0,)
        return (r["snapshot"] == "live", v)   # live first on reverse sort

    rows.sort(key=sort_key, reverse=True)
    if verify:
        with ThreadPoolExecutor(max_workers=6) as ex:
            for r, info in zip(rows, ex.map(lambda r: _head_any_host(r["url"]), rows)):
                r.update(info)
    return rows, skipped


MOD_WORDS = r"\b(mod|mods|apk|premium|pro|full|menu|unlocked|unlimited|money|coins|gems|free|original|android1)\b"


def _norm(name: str) -> str:
    """App name with MOD tags and parentheticals stripped, for sibling matching."""
    t = re.sub(r"\([^)]*\)", " ", name)
    t = re.sub(MOD_WORDS, " ", t, flags=re.I)
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def variants(rel: Release, limit: int = 12) -> list[Release]:
    """Other posts on the site for the same app (MOD menu vs money vs original).

    an1 keeps one file per post, so a "different version" that is not a later
    build of the same post is almost always a sibling post with its own id and
    its own ``-dw`` page.  Search the app name and keep the hits whose title
    starts with the same base name.
    """
    if not rel.title:
        return []
    base = _norm(rel.title)
    hits = [u for u in search(rel.title.split("(")[0].strip(), limit=25)
            if int(re.search(r"/(\d+)-", u).group(1)) != rel.post_id]
    out: list[Release] = []
    for u in hits[:limit]:
        try:
            r = resolve(u)
        except Exception:
            continue
        if r.title and _norm(r.title) == base:   # exact app, not "X 2" or "X City"
            out.append(r)
    return out


def render_variants(base: Release, others: list[Release]) -> str:
    if not others:
        return f"{base.title}  -- no sibling posts found"
    lines = [f"{base.title}  (post {base.post_id}, {base.version or '?'}) -- {len(others)} sibling post(s)", ""]
    for r in others:
        mod = ""
        m = re.search(r"\(([^)]*)\)", r.title or "")
        if m:
            mod = m.group(1)
        f = r.files[0]["url"] if r.files else "(none)"
        lines.append(f"  {r.post_id:>5}  {r.version or '?':<16} {mod[:34]:<34} {f}")
    return "\n".join(lines)


def render_history(rel: Release, rows: list[dict], skipped: list[str] | None = None) -> str:
    out = [f"{rel.title or '?'}  (post {rel.post_id}) -- {len(rows)} build(s) known", ""]
    for r in rows:
        when = "live now" if r["snapshot"] == "live" else r["snapshot"][:8]
        st = r.get("status")
        state = "OK " if st == 200 else ("404" if st == 404 else str(st or "?"))
        size = human(r.get("bytes") or 0) if st == 200 else "-"
        out.append(f"  {state}  {size:>8}  {when:>10}  {r['version'] or '?':<18} {r['url']}")
    out.append("")
    live = [r for r in rows if r.get("status") == 200]
    dead = [r for r in rows if r.get("status") != 200]
    out.append(f"  -> {len(live)} downloadable, {len(dead)} purged from the CDN")
    if skipped:
        out.append(f"  !! {len(skipped)} snapshot(s) could not be read "
                   f"(archive throttling): {', '.join(skipped)}")
    return "\n".join(out)


def human(n: int | None) -> str:
    if not n:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}"
        n /= 1024
    return str(n)


def download(rel: Release, dest: str, file_index: int = 0) -> str:
    f = rel.files[file_index]
    os.makedirs(dest, exist_ok=True)
    out = os.path.join(dest, f["filename"])
    if shutil.which("aria2c"):
        cmd = ["aria2c", "-c", "-x8", "-s8", "-k1M", "--auto-file-renaming=false",
               "--summary-interval=10", "-d", dest, "-o", f["filename"], f["url"]]
    else:
        cmd = ["curl", "-L", "-C", "-", "--retry", "3", "-o", out, f["url"]]
    print(f"$ {' '.join(cmd)}", file=sys.stderr)
    subprocess.run(cmd, check=True)
    return out


def _ver_eq(a: str | None, b: str | None) -> bool:
    """Loose version equality: "4.4.3" matches "4.4.3.4", "6.24.78_ww" == "6.24.78_ww"."""
    if not a or not b:
        return False
    norm = lambda v: v.replace("_", ".").strip(".").lower()
    x, y = norm(a), norm(b)
    return x == y or x.startswith(y + ".") or y.startswith(x + ".")


def best_match(query: str, verify: bool = False, probe: int = 3) -> tuple[Release | None, list[dict], dict]:
    """find() + version-aware disambiguation against the resolved pages.

    Duplicate posts are real (ES File Explorer exists as 2898 and 2570), so when
    the query names a version, resolve the top candidates and prefer the one whose
    page actually reports that version.
    """
    ranked, info = find(query)
    if not ranked:
        return None, ranked, info
    want = None
    m = re.search(r"\b(\d+(?:[._]\d+)+[a-z]*)\b", query)
    if m:
        want = m.group(1).replace("_", ".")
    cands = ranked[:max(1, probe)] if want else ranked[:1]
    best, best_rel = ranked[0], None
    for it in cands:
        try:
            rel = resolve(it["url"], verify=verify)
        except FetchError:
            continue
        if best_rel is None:
            best_rel, best = rel, it
        if want and _ver_eq(want, rel.version):
            best_rel, best = rel, it
            break
    return best_rel, ranked, info


def render(rel: Release) -> str:
    lines = []
    head = f"{rel.title or '?'}"
    if rel.version:
        head += f"  v{rel.version}"
    lines.append(head)
    if rel.developer:
        lines.append(f"  developer : {rel.developer}")
    if rel.category:
        lines.append(f"  category  : {rel.category}")
    if rel.size or rel.os:
        lines.append(f"  size/os   : {rel.size or '?'}  ({rel.os or 'Android'})")
    if rel.updated:
        lines.append(f"  updated   : {rel.updated}")
    if rel.rating:
        lines.append(f"  rating    : {rel.rating}")
    if rel.post_id:
        lines.append(f"  post id   : {rel.post_id}")
    lines.append(f"  page      : {rel.source}")
    if rel.dw_page:
        lines.append(f"  dw page   : {rel.dw_page}")
    if not rel.files:
        lines.append("  !! no direct file found (page may need OBB install)")
    for f in rel.files:
        extra = ""
        if "bytes" in f and f.get("bytes"):
            extra = f"  [{f.get('status')} {human(f['bytes'])} {f.get('type') or ''}{' resumable' if f.get('resumable') else ''}]"
        lines.append(f"  FILE      : {f['url']}{extra}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Resolve an1.com APK pages to direct download URLs")
    ap.add_argument("targets", nargs="*", help="article URL, post id, or search term")
    ap.add_argument("--search", metavar="Q", help="search only, print article URLs")
    ap.add_argument("--find", metavar="Q",
                    help="search by app name, rank locally, resolve the best hit")
    ap.add_argument("--list", metavar="CAT", help="category to enumerate, e.g. games/action")
    ap.add_argument("--pages", default="1", help="page range for --list, e.g. 1-5")
    ap.add_argument("--verify", action="store_true", help="HEAD each file for size/type")
    ap.add_argument("--variants", action="store_true",
                    help="find sibling posts for the same app (MOD variants)")
    ap.add_argument("--versions", action="store_true",
                    help="list every build of the post (live + Wayback snapshots) with liveness")
    ap.add_argument("--json", metavar="PATH", nargs="?", const="-", help="emit JSON (to PATH or stdout)")
    ap.add_argument("--download", metavar="DIR", help="download the first file to DIR")
    ap.add_argument("--build", metavar="VER",
                    help="with --versions: download only this build (e.g. 15.0.0)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--rate", type=float, default=0.0, help="sleep seconds between bulk requests")
    args = ap.parse_args(argv)

    if args.search:
        for h in find(args.search)[0]:
            print(f"{h['title']}\n  {h['url']}")
        return 0

    if args.find:
        rel, ranked, info = best_match(args.find, verify=args.verify)
        if not ranked or rel is None:
            print(f"no results for {args.find!r} (tried {info['used']!r})", file=sys.stderr)
            return 1
        if args.json != "-":
            print(f"query {args.find!r} -> used {info['used']!r} "
                  f"(site counter: {info['count']}, {len(ranked)} ranked)")
            for it in ranked[:5]:
                print(f"  {it['score']:>4}  {it['id']:>5}  {it['title'][:60]}")
            print()
            print(render(rel))
            if ranked[0]["score"] < 0.5:
                print("\n  !! weak match -- check the title above before trusting this", file=sys.stderr)
        if args.json:
            payload = {"query": args.find, "used": info["used"], "candidates": ranked,
                       "best": asdict(rel)}
            if args.json == "-":
                print(json.dumps(payload, indent=2))
            else:
                with open(args.json, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, indent=2)
        if args.download and rel.files:
            download(rel, args.download)
        return 0

    targets: list[str] = list(args.targets)
    if args.list:
        lo, _, hi = args.pages.partition("-")
        pages = range(int(lo), int(hi or lo) + 1)
        found = listing(args.list, pages)
        print(f"# {len(found)} article URLs in {args.list} pages {args.pages}", file=sys.stderr)
        targets.extend(found)
    if not targets:
        ap.print_help()
        return 2

    if args.variants:
        if len(targets) != 1:
            print("--variants takes a single target", file=sys.stderr)
            return 2
        base = resolve(targets[0])
        others = variants(base)
        if args.json != "-":
            print(render_variants(base, others))
        if args.json:
            payload = {"base": asdict(base), "siblings": [asdict(o) for o in others]}
            if args.json == "-":
                print(json.dumps(payload, indent=2))
        return 0

    if args.versions:
        if len(targets) != 1:
            print("--versions takes a single target", file=sys.stderr)
            return 2
        rel = resolve(targets[0])
        rows, skipped = version_history(rel, verify=True)
        if args.json != "-":
            print(render_history(rel, rows, skipped))
        if args.download:
            want = [r for r in rows if r.get("status") == 200
                    and (not args.build or r.get("version") == args.build)]
            for r in want:
                print(f"downloading {r['version']} -> {r['filename']}", file=sys.stderr)
                download(Release(source=rel.source, files=[r]), args.download)
        if args.json:
            dump = {"post_id": rel.post_id, "title": rel.title,
                    "versions": rows, "unreadable_snapshots": skipped}
            if args.json == "-":
                print(json.dumps(dump, indent=2))
            else:
                with open(args.json, "w", encoding="utf-8") as fh:
                    json.dump(dump, fh, indent=2)
                print(f"-> {args.json}", file=sys.stderr)
        return 0

    results: list[Release] = []
    if len(targets) == 1:
        results.append(resolve(targets[0], verify=args.verify))
    else:
        def job(t: str) -> Release | None:
            try:
                r = resolve(t, verify=args.verify)
                if args.rate:
                    time.sleep(args.rate)
                return r
            except Exception as e:  # keep bulk runs alive
                print(f"[fail] {t}: {e}", file=sys.stderr)
                return None
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            results = [r for r in ex.map(job, targets) if r]

    if args.json != "-":            # keep stdout pure JSON when piping
        for rel in results:
            print(render(rel))
            print()

    if args.json:
        payload = [asdict(r) for r in results]
        if args.json == "-":
            print(json.dumps(payload, indent=2))
        else:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
            print(f"-> {args.json}", file=sys.stderr)

    if args.download:
        for rel in results:
            if rel.files:
                print(f"downloading {rel.files[0]['filename']}", file=sys.stderr)
                download(rel, args.download)
    return 0 if any(r.files for r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
