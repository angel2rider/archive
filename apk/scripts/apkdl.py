#!/usr/bin/env python3
"""apkvision.org / liteapks.com / modyolo.com -> direct APK URL.

Three more Android sources in the same shape as an1dl.py and rockmodsdl.py:
search a name, get a release, resolve the real file, verify it. Everything
below was measured live (Dec 2026). The per-site notes are the interesting
part, because two of these do not behave the same on every hostname of the
same domain.

apkvision.org  --  WORKS COMPLETELY, no browser, no cookies
    GET  /?s=<q>                        -> <a class="apk-browse-card" href=...>
                                           with __title and __version spans
    GET  /app/<cat>/<slug>-<id>/        -> one /download/<tag>/ per variant
    GET  .../download/<tag>/            -> the page shows "Just a moment /
                                           Getting your link ready" with
                                           data-download-seconds="7". IT IS
                                           COSMETIC. The real anchor is in the
                                           same HTML inside <div
                                           class="download-ready">:
                                             <a class="fdl-btn downad"
                                                href="https://dl.apkvision.org/...apk">
    HEAD dl.apkvision.org               -> 200, accept-ranges: bytes

liteapks.com  --  resolves, but the file CDN blocks the edge
    /<slug>.html and /apps /games need Chrome's TLS fingerprint (curl_cffi
    impersonate="chrome"), but /?s= SEARCH IS CLOUDFLARE-GATED, so search
    scans the listings locally instead.
    GET /download/<slug>-<id>/<n>  -> <div data-post-id=".." data-file-index=".."
                                          data-link="<BASE64 of the .apk URL>">
    The raw .dev URL 403s ("Access is not allowed.") -- until you add the
    two guards site.js adds: ?token=btoa(btoa(now+3h)) and a liteapks
    Referer on the request. Then it serves the real versioned file (206).
    A second attribute, data-dl, enrolls some apps in an openmods affiliate
    chain (JSON {"go": ...} -> 302s); it works with the same pinned referer
    but serves a different/older build, so it is only a fallback.

modyolo.com  --  site works on www., only the file host is walled
    THE APEX IS CHALLENGED, www. IS NOT. That is the whole trick:
        https://modyolo.com/          403 "Just a moment..."
        https://www.modyolo.com/      200, no challenge
        https://files-3.modyolo.com/  403 "Performing security verification"
    So pages are fetched with www pinned, and apex URLs found in HTML
    ("http://modyolo.com/<slug>.html") are rewritten to www before use.
    GET /?s=<q>              -> <a class="... archive-post" href=.. title=..>
    GET /<slug>.html         -> title carries the version
    GET /download/<s>-<id>   -> one files-<n>.modyolo.com URL per file
    The file host needs a browser-minted cf_clearance (headless never clears
    the non-interactive variant; see docs/clearance-notes.md). Supply it with
    --cookie / --cookie-file and the last hop works.

CLI
    python3 apk/scripts/apkdl.py doctor
    python3 apk/scripts/apkdl.py --find spotify
    python3 apk/scripts/apkdl.py spotify --site apkvision
    python3 apk/scripts/apkdl.py apkvision:https://apkvision.org/app/.../
    python3 apk/scripts/apkdl.py spotify --site apkvision --variants
    python3 apk/scripts/apkdl.py spotify --site apkvision --download downloads/
    python3 apk/scripts/apkdl.py save-cookie "cf_clearance=..." --ua "Mozilla/5.0 ..."
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field, asdict
from urllib.parse import quote, unquote, urlparse

try:
    from curl_cffi import requests as cffi
except ImportError:
    print("error: needs curl_cffi  (pip install 'curl_cffi>=0.7')", file=sys.stderr)
    raise SystemExit(1)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
COOKIE_CACHE = os.path.expanduser("~/.apkdl_cookies.json")
IMPERSONATE = "chrome"


class FetchError(RuntimeError):
    pass


class NeedsClearance(FetchError):
    """A host wants a browser-minted cookie we do not have."""


_LOCAL = threading.local()
_COOKIES: dict[str, str] = {}
_UA_OVERRIDE: str | None = None


def session():
    """One curl_cffi session per thread: sessions are not thread-safe."""
    s = getattr(_LOCAL, "session", None)
    if s is None:
        s = cffi.Session(impersonate=IMPERSONATE)
        _LOCAL.session = s
    return s


def parse_cookie_string(s: str) -> dict[str, str]:
    out = {}
    for part in s.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def load_cookies(path=None) -> dict:
    p = path or COOKIE_CACHE
    if not os.path.exists(p):
        return {}
    try:
        raw = json.load(open(p))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(raw.get("cookies"), dict):
        return raw["cookies"]
    if isinstance(raw.get("cookie"), str):
        return parse_cookie_string(raw["cookie"])
    return {k: v for k, v in raw.items() if isinstance(v, str)}


def load_ua(path=None):
    p = path or COOKIE_CACHE
    if not os.path.exists(p):
        return None
    try:
        raw = json.load(open(p))
    except (OSError, json.JSONDecodeError):
        return None
    return raw.get("ua") or raw.get("user_agent")


def save_cookies(cookies, ua, path=None):
    p = path or COOKIE_CACHE
    payload = {"cookies": cookies, "ua": ua or _UA_OVERRIDE or UA, "saved": int(time.time())}
    with open(p, "w") as f:
        json.dump(payload, f, indent=1)
    os.chmod(p, 0o600)
    return p


def _headers(referer=None, url="") -> dict:
    h = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
         "Accept-Language": "en-US,en;q=0.9",
         "User-Agent": _UA_OVERRIDE or UA}
    if referer:
        h["Referer"] = referer
    if _COOKIES and ("modyolo" in url or "liteapks" in url):
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in _COOKIES.items())
    return h


def fetch(url, referer=None, timeout=30, tries=2) -> str:
    last = None
    for attempt in range(tries):
        try:
            r = session().get(url, headers=_headers(referer, url), timeout=timeout,
                              allow_redirects=True)
        except Exception as e:
            last = e
            time.sleep(1.0 * (attempt + 1))
            continue
        body = r.text
        if r.status_code == 403 and ("Just a moment" in body
                                     or "security verification" in body
                                     or "Access is not allowed" in body):
            raise NeedsClearance(f"{url} -> HTTP 403 (Cloudflare / edge block)")
        if r.status_code >= 400:
            raise FetchError(f"{url} -> HTTP {r.status_code}")
        return body
    raise FetchError(f"{url} failed after {tries} tries: {last}")


def head_info(url, referer=None, timeout=40) -> dict:
    saw_403 = False
    for method in ("HEAD", "GET"):
        try:
            if method == "HEAD":
                r = session().head(url, headers=_headers(referer, url), timeout=timeout,
                                   allow_redirects=True)
            else:
                r = session().get(url, headers={**_headers(referer, url), "Range": "bytes=0-0"},
                                  timeout=timeout, allow_redirects=True, stream=True)
        except Exception:
            continue
        if r.status_code in (200, 206):
            h = r.headers
            size = h.get("Content-Length")
            if h.get("Content-Range"):
                size = h["Content-Range"].split("/")[-1]
            info = {"status": r.status_code,
                    "bytes": int(size) if size and size.isdigit() else None,
                    "type": h.get("Content-Type"),
                    "resumable": (h.get("Accept-Ranges") or "").lower() == "bytes",
                    "filename": _cd_name(h.get("Content-Disposition"))}
            try:
                r.close()
            except Exception:
                pass
            return info
        if r.status_code == 403:
            # some edges refuse HEAD but serve GET -- try the next method
            saw_403 = True
            try:
                r.close()
            except Exception:
                pass
            continue
    if saw_403:
        return {"status": 403, "error": "edge blocked (403)"}
    return {"status": None, "error": "unreachable"}


def _cd_name(cd):
    if not cd:
        return None
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd, re.I)
    return unquote(m.group(1).strip()) if m else None


def _txt(fragment: str) -> str:
    s = re.sub(r"<svg[\s\S]*?</svg>", " ", fragment, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&amp;", "&").replace("&quot;", '"')
    s = re.sub(r"&#0?39;|&#x27;", "'", s)
    return re.sub(r"\s+", " ", s).strip()


def _one(pattern, text, flags=re.S):
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None


def human(n) -> str:
    if not n:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def core_name(title: str) -> str:
    t = re.sub(r"\([^)]*\)", " ", title)
    t = re.sub(r"\bv?\d+(?:\.\d+)+[\w.\-]*", " ", t)
    t = re.sub(r"\b(MOD|APK|XAPK|Download|Premium|Free)\b", " ", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip()


def tokens(s: str) -> list:
    return [w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 1]


def score(query, title, slug="") -> float:
    tt = tokens(core_name(title))
    if not query or not tt:
        return 0.0
    hit = sum(1 for w in query if any(t.startswith(w) for t in tt))
    exact = sum(1 for w in query if w in tt)
    segs = set(tokens(slug.replace("-", " ")))
    in_slug = sum(1 for w in query if w in segs)
    extra = max(0, len(tt) - len(query))
    return (hit / len(query)) * 70 + (exact / len(query)) * 20 + (in_slug / len(query)) * 10 - extra


@dataclass
class Variant:
    site: str
    label: str | None = None
    size: str | None = None
    file_type: str | None = None
    url: str | None = None
    page: str | None = None
    verified: dict | None = None
    note: str | None = None


@dataclass
class Release:
    site: str
    slug: str
    url: str
    title: str | None = None
    name: str | None = None
    version: str | None = None
    developer: str | None = None
    variants: list = field(default_factory=list)


class ApkVision:
    key = "apkvision"
    host = "https://apkvision.org"
    status = "full"

    def search(self, q: str) -> list:
        html = fetch(f"{self.host}/?s={quote(q)}")
        out, seen = [], set()
        for m in re.finditer(r"(<a[^>]*apk-browse-card[^>]*>)([\s\S]*?)</a>", html):
            head, inner = m.group(1), m.group(2)
            href = _one(r'href="([^"]+)"', head)
            if not href or href in seen:
                continue
            seen.add(href)
            title = _one(r'apk-browse-card__title">([^<]+)<', inner) or _txt(inner)
            ver = _one(r'apk-browse-card__version">\s*v?([^<]+)<', inner)
            out.append({"site": self.key, "title": title, "version": ver,
                        "slug": href.rstrip("/").split("/")[-1], "url": href})
        return out

    def release(self, url: str) -> Release:
        html = fetch(url)
        slug = url.rstrip("/").split("/")[-1]
        title = _one(r"<title[^>]*>([\s\S]*?)</title>", html)
        title = re.sub(r"\s*APK Download.*$", "", title or "", flags=re.I).strip() or None
        ver = _one(r"<title>[^<]*?\bv([0-9][0-9A-Za-z._\-]*)\b", html)
        rel = Release(site=self.key, slug=slug, url=url, title=title, version=ver)
        rel.name = core_name(title or slug) or slug
        seen = set()
        for m in re.finditer(r'href="([^"]*/download/[^"]+)"', html):
            href = m.group(1)
            if href in seen or href.endswith("#download"):
                continue
            seen.add(href)
            rel.variants.append(Variant(site=self.key,
                                        label=href.rstrip("/").split("/")[-1], page=href))
        return rel

    def variant_files(self, v: Variant, referer=None) -> list:
        if not v.page:
            return [v]
        html = fetch(v.page, referer=referer)
        found = []
        fname = _one(r"apk-download-filename[\s\S]{0,200}?<p>([^<]+)</p>", html)
        for m in re.finditer(r'<a[^>]*class="[^"]*fdl-btn[^"]*"[^>]*href="([^"]+)"([\s\S]{0,900}?)</a>', html):
            href, inner = m.group(1), m.group(2)
            size = _one(r"(\d+(?:\.\d+)?\s*(?:MB|GB|KB))", _txt(inner))
            found.append(Variant(site=self.key, label=v.label, size=size,
                                 file_type=(os.path.splitext(fname or href)[1].lstrip(".") or "apk").lower(),
                                 url=href, page=v.page, note=fname))
        if not found:
            for href in dict.fromkeys(re.findall(r'href="(https://dl\.apkvision\.org/[^"]+)"', html)):
                found.append(Variant(site=self.key, label=v.label, url=href, page=v.page))
        return found or [v]


class LiteApks:
    key = "liteapks"
    host = "https://liteapks.com"
    status = "works"
    _listing_cache = None

    def search(self, q: str) -> list:
        if self._listing_cache is None:
            items = []
            for path in ("/apps", "/games"):
                try:
                    html = fetch(self.host + path)
                except FetchError:
                    continue
                for m in re.finditer(r'href="(?:https://liteapks\.com)?/([a-z0-9\-]+)\.html"', html):
                    slug = m.group(1)
                    if re.match(r"^(about|contact|privacy|terms|dmca|apk-downloader)$", slug):
                        continue
                    # card title sits in an img alt / heading shortly after the href;
                    # cards are longer than a tight </a> window, so look ahead
                    window = html[m.end():m.end() + 1200]
                    title = (_one(r'alt="([^"]{2,80})"', window)
                             or _one(r"<h[23][^>]*>([\s\S]{0,120}?)</h[23]>", window)
                             or slug.replace("-", " ").title())
                    items.append({"site": self.key, "slug": slug,
                                  "title": _txt(title)[:120],
                                  "version": None, "url": f"{self.host}/{slug}.html"})
            seen = set()
            self._listing_cache = [i for i in items
                                   if not (i["slug"] in seen or seen.add(i["slug"]))]
        ql = tokens(q)
        return [i for i in self._listing_cache if any(w in i["slug"] for w in ql)]

    def release(self, url: str) -> Release:
        if not url.startswith("http"):
            url = f"{self.host}/{url.lstrip('/')}"
        if not url.endswith(".html"):
            url = url.rstrip("/") + ".html"
        html = fetch(url)
        slug = url.rstrip("/").split("/")[-1].replace(".html", "")
        title = _one(r"<title[^>]*>([\s\S]*?)</title>", html)
        title = re.sub(r"\s*Download\s*$", "", title or "").strip() or None
        ver = _one(r"\bv?([0-9]+(?:\.[0-9]+){1,4})\b", title or "")
        rel = Release(site=self.key, slug=slug, url=url, title=title, version=ver)
        rel.name = core_name(title or slug) or slug
        for href in dict.fromkeys(re.findall(r'href="(https://liteapks\.com/download/[a-z0-9\-]+)"', html)):
            rel.variants.append(Variant(site=self.key, label="mirror set", page=href))
        return rel

    @staticmethod
    def _mirror_files(html: str, page: str, tag: str) -> list:
        """One mirror page -> [direct CDN variant, openmods affiliate variant].

        The direct link only works with BOTH guards the site's own JS adds:
        ?token=btoa(btoa(now+3h)) and a liteapks Referer. Either missing
        gets a bare 403 "Access is not allowed." from the .dev edge.
        """
        out = []
        link_m = re.search(r'data-link="([^"]+)"', html)
        dl_m = re.search(r'data-dl="([^"]+)"', html)
        if link_m:
            direct = _b64(link_m.group(1))
            if direct:
                at = html.find(link_m.group(1))
                size = _one(r"(\d+(?:\.\d+)?\s*(?:MB|GB|KB))", html[max(0, at - 600):at])
                out.append(Variant(
                    site=LiteApks.key, label=f"{tag} (direct)", size=size,
                    url=_lite_tokenize(direct), page=page,
                    file_type=(os.path.splitext(unquote(direct))[1].lstrip(".") or "apk").lower(),
                    note=unquote(os.path.basename(urlparse(direct).path))))
        if dl_m:
            decision = _b64(dl_m.group(1))
            if decision:
                final = _openmods_resolve(decision, page) or decision
                out.append(Variant(
                    site=LiteApks.key, label=f"{tag} (openmods affiliate)",
                    url=final, page=page,
                    file_type=(os.path.splitext(unquote(urlparse(final).path))[1].lstrip(".") or "apk").lower(),
                    note="affiliate build may differ from the named version"))
        return out

    def variant_files(self, v: Variant, referer=None) -> list:
        if not v.page:
            return [v]
        html = fetch(v.page, referer=referer)
        direct = self._mirror_files(html, v.page, "file")
        if direct:
            return direct
        # chooser page: each /<n> tab is a mirror page of its own
        out = []
        for i, href in enumerate(dict.fromkeys(
                re.findall(r'href="(https://liteapks\.com/download/[a-z0-9\-]+/\d+)"', html)), 1):
            try:
                sub = fetch(href, referer=v.page)
            except FetchError:
                continue
            out.extend(self._mirror_files(sub, href, f"mirror {i}"))
        return out or [v]


def _b64(s: str):
    try:
        d = base64.b64decode(s + "=" * (-len(s) % 4)).decode("utf-8", "replace")
        return d if d.startswith("http") else None
    except Exception:
        return None


def _lite_tokenize(url: str) -> str:
    """Append liteapks' download token: btoa(btoa(now + 3h)).

    Mirrors site.js exactly: token = btoa(btoa(String(exp))).  Without it
    (or without a liteapks Referer on the request) download.liteapks.dev
    answers 403 "Access is not allowed."  Generate fresh per resolve --
    the expiry is 3 hours out, so a cached URL rots.
    """
    exp = int(time.time()) + 3 * 3600
    token = base64.b64encode(base64.b64encode(str(exp).encode())).decode()
    sep = "&" if "?" in url else "?"
    # some mirrors ship already-percent-encoded names; keep % intact
    return quote(url, safe=":/%") + sep + "token=" + quote(token, safe="")


def _openmods_resolve(decision_url: str, referer: str) -> str | None:
    """Follow the openmods affiliate chain to its final file URL.

    GET decision (credentials omitted, as site.js does) -> JSON {"go": ...}
    -> 302s to the file host.  Referer stays pinned to the liteapks mirror
    page on every hop: with the openmods URL as referer the .dev edge 403s,
    with the liteapks page it serves the file.  Returns None on any failure
    so the caller can fall back to the decision URL itself.
    """
    try:
        r = cffi.get(decision_url, impersonate=IMPERSONATE, timeout=25,
                     allow_redirects=False,
                     headers={"User-Agent": _UA_OVERRIDE or UA, "Referer": referer,
                              "Accept": "application/json, text/javascript, */*; q=0.01"})
        if r.status_code != 200:
            return None
        go = r.json().get("go")
        if not go:
            return None
        r2 = cffi.get(go, impersonate=IMPERSONATE, timeout=40, stream=True,
                      allow_redirects=True,
                      headers={"User-Agent": _UA_OVERRIDE or UA, "Referer": referer,
                               "Range": "bytes=0-0"})
        final = r2.url if r2.status_code in (200, 206) else None
        try:
            r2.close()
        except Exception:
            pass
        return final
    except Exception:
        return None


class Modyolo:
    key = "modyolo"
    host = "https://www.modyolo.com"
    apex = "https://modyolo.com"
    status = "cdn-needs-clearance"

    def _pin(self, url: str) -> str:
        """Apex is Cloudflare-challenged; www is not. Always pin www."""
        return re.sub(r"^https?://(?:www\.)?modyolo\.com", self.host, url)

    def search(self, q: str) -> list:
        html = fetch(f"{self.host}/?s={quote(q)}")
        out = []
        for m in re.finditer(r'<a[^>]*class="[^"]*archive-post[^"]*"[^>]*href="([^"]+)"[^>]*title="([^"]*)"', html):
            href, title = self._pin(m.group(1)), m.group(2)
            slug = href.rstrip("/").split("/")[-1].replace(".html", "")
            if any(o["slug"] == slug for o in out):
                continue
            out.append({"site": self.key, "title": title, "slug": slug,
                        "version": None, "url": href})
        return out

    def release(self, url: str) -> Release:
        url = self._pin(url)
        if not url.endswith(".html"):
            url = url.rstrip("/") + ".html"
        html = fetch(url)
        slug = url.rstrip("/").split("/")[-1].replace(".html", "")
        title = _one(r"<title[^>]*>([\s\S]*?)</title>", html)
        title = re.sub(r"\s*Download\s*$", "", title or "").strip() or None
        ver = _one(r"\bv([0-9]+(?:\.[0-9]+){1,4})\b", title or "")
        rel = Release(site=self.key, slug=slug, url=url, title=title, version=ver)
        rel.name = core_name(title or slug) or slug
        for href in dict.fromkeys(re.findall(r'href="((?:https?://(?:www\.)?modyolo\.com)?/download/[^"]+)"', html)):
            rel.variants.append(Variant(site=self.key, label="download page", page=self._pin(href)))
        return rel

    def variant_files(self, v: Variant, referer=None) -> list:
        if not v.page:
            return [v]
        page = self._pin(v.page)
        html = fetch(page, referer=referer)

        # Two shapes exist. Some posts link the file hosts directly; others are a
        # chooser that points at /<n> sub-pages which hold the real anchors.
        if not re.search(r'href="https://files-\d+\.modyolo\.com/', html):
            subs = list(dict.fromkeys(re.findall(
                r'href="((?:https?://(?:www\.)?modyolo\.com)?/download/[a-z0-9\-]+/\d+)"', html)))
            gathered = []
            for sub in subs:
                try:
                    sub_html = fetch(self._pin(sub), referer=page)
                except FetchError:
                    continue
                gathered.extend(self._anchors(sub_html, self._pin(sub)))
            if gathered:
                return gathered
            return [Variant(site=self.key, label="no direct file",
                            page=page, note="post exposes no files-<n>.modyolo.com anchor")]

        found = self._anchors(html, page)
        if not found:
            return [Variant(site=self.key, label="no direct file", page=page,
                            note="download page carried no files-<n>.modyolo.com anchor")]
        return found

    def _anchors(self, html: str, page: str) -> list:
        out = []
        for m in re.finditer(r'<a[^>]*href="(https://files-\d+\.modyolo\.com/[^"]+)"', html):
            href = m.group(1)
            ctx = _txt(html[max(0, m.start() - 700):m.start()])
            label = _one(r"(Download\s+(?:apk|xapk|zip))", ctx) or "file"
            size = _one(r"(\d+(?:\.\d+)?\s*(?:MB|GB|M))\b", ctx)
            fname = unquote(os.path.basename(urlparse(href).path))
            out.append(Variant(site=self.key, label=label, size=size, url=href, page=page,
                               file_type=(os.path.splitext(fname)[1].lstrip(".") or "apk").lower(),
                               note=fname))
        return out


SITES = {s.key: s for s in (ApkVision(), LiteApks(), Modyolo())}


def find(term: str, sites: list, limit: int = 8) -> list:
    q = tokens(term)
    hits = []
    for key in sites:
        try:
            found = SITES[key].search(term)
        except NeedsClearance as e:
            print(f"  {key}: needs clearance ({e})", file=sys.stderr)
            continue
        except FetchError as e:
            print(f"  {key}: {e}", file=sys.stderr)
            continue
        for h in found:
            h["score"] = round(score(q, h.get("title") or "", h["slug"]), 1)
        hits.extend(found)
    hits.sort(key=lambda h: -h["score"])
    return hits[:limit]


def download(v: Variant, dest: str, referer=None) -> str:
    os.makedirs(dest, exist_ok=True)
    name = (v.verified or {}).get("filename")
    if not name and v.note and "." in v.note:
        name = v.note
    if not name:
        name = unquote(os.path.basename(urlparse(v.url or "").path)) or "download.apk"
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    path = os.path.join(dest, name)
    tmp = path + ".part"
    r = session().get(v.url, headers=_headers(referer or v.page, v.url),
                      timeout=90, allow_redirects=True, stream=True)
    if r.status_code == 403:
        raise NeedsClearance("file host refused the download (403) - supply a clearance cookie")
    if r.status_code >= 400:
        raise FetchError(f"download -> HTTP {r.status_code}")
    want = int(r.headers.get("Content-Length") or 0)
    total, last = 0, 0.0
    with open(tmp, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            if not chunk:
                break
            f.write(chunk)
            total += len(chunk)
            now = time.time()
            if now - last > 0.6:
                last = now
                pct = f"{total * 100 / want:.0f}%" if want else human(total)
                print(f"\r  {human(total)}" + (f" / {human(want)}  {pct}" if want else ""),
                      end="", file=sys.stderr)
    print(file=sys.stderr)
    if want and total < want:
        raise FetchError(f"short read: {total} of {want} bytes")
    os.replace(tmp, path)
    return path


def render_release(rel: Release) -> str:
    lines = [f"{rel.name or rel.slug}   [{rel.site}]"]
    if rel.title:
        lines.append(f"  title    {rel.title}")
    if rel.version:
        lines.append(f"  version  {rel.version}")
    lines.append(f"  page     {rel.url}")
    if rel.variants:
        lines.append("  files")
        for v in rel.variants:
            bits = [b for b in (v.label, v.file_type, v.size) if b]
            lines.append(f"    - {' | '.join(bits) or 'file'}")
            if v.note:
                lines.append(f"        name {v.note}")
            if v.url:
                lines.append(f"        url  {v.url}")
    return "\n".join(lines)



# --------------------------------------------------------------------------
# interactive clearance harvest
# --------------------------------------------------------------------------
# liteapks is deliberately absent: download.liteapks.dev answers
# "Access is not allowed." with no challenge at all, so no cookie can ever
# clear it. Only hosts that present a solvable challenge belong here.
_ACTIVE_HARVEST_SITES = ["modyolo"]

HARVEST_TARGETS = [
    ("modyolo", "https://files-3.modyolo.com/"),
    ("modyolo", "https://files-2.modyolo.com/"),
]


def harvest(url=None, timeout=300, headed=True, sites=None) -> int:
    """Open a real browser, let the human clear the challenge, save the cookie.

    cf_clearance is bound to the origin that minted it AND to the exact
    User-Agent, so this must run on this machine, headed, once per host.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("error: needs playwright", file=sys.stderr)
        return 1

    wanted = sites or _ACTIVE_HARVEST_SITES
    targets = [t for t in HARVEST_TARGETS if t[0] in wanted]
    if url:
        targets = [("manual", url)]

    profile = os.path.expanduser("~/.apkdl_browser")
    os.makedirs(profile, exist_ok=True)

    print("opening a browser window...", file=sys.stderr)
    print("  click through the Cloudflare check on each tab.", file=sys.stderr)
    print("  the cookie saves automatically once it is issued.", file=sys.stderr)
    print(f"  timing out in {timeout}s.", file=sys.stderr)
    print("", file=sys.stderr)

    cookies = []
    ua = None

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            profile,
            channel="chrome",
            headless=not headed,
            viewport={"width": 1280, "height": 900},
            locale="en-US",
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            ctx.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")
        except Exception:
            pass

        # one tab per host: a single reused page would navigate away from each
        # challenge before the human could click it
        pages = {}
        for label, target in targets:
            pg = ctx.new_page()
            try:
                pg.goto(target, wait_until="domcontentloaded", timeout=45000)
            except Exception as e:
                print(f"  [{label}] goto failed: {str(e)[:80]}", file=sys.stderr)
            pages[label] = pg
            print(f"  [{label}] tab open -> {target}", file=sys.stderr)

        deadline = time.time() + timeout
        last_msg = ""
        while time.time() < deadline:
            try:
                ck = ctx.cookies()
            except Exception:
                break
            got = sorted({c["domain"] for c in ck if c["name"] == "cf_clearance"})
            msg = f"  clearance on: {', '.join(got) if got else '(pending)'}"
            if msg != last_msg:
                print(msg, file=sys.stderr)
                last_msg = msg
            if len(got) >= len(targets):
                print("  all hosts cleared.", file=sys.stderr)
                break
            time.sleep(1.0)

        for pg in pages.values():
            try:
                ua = pg.evaluate("navigator.userAgent")
                break
            except Exception:
                continue
        try:
            cookies = ctx.cookies()
        except Exception:
            cookies = []
        try:
            ctx.close()
        except Exception:
            pass

    keep = [c for c in cookies
            if c["name"] in ("cf_clearance", "__cf_bm", "cf_bm")]
    if not keep:
        print("\nno clearance cookie was issued.", file=sys.stderr)
        return 1

    flat = {c["name"]: c["value"] for c in keep}
    p = save_cookies(flat, ua)
    print(f"\nsaved {len(flat)} cookie(s) to {p}", file=sys.stderr)
    print(f"  names: {', '.join(sorted(flat))}", file=sys.stderr)
    print(f"  ua:    {(ua or '?')[:70]}", file=sys.stderr)
    for c in keep:
        print(f"  {c['name']:14s} {c['domain']}", file=sys.stderr)
    return 0

def doctor(sites: list) -> int:
    print(f"{'site':10s} {'fetch':9s} status")
    for key in sites:
        s = SITES[key]
        try:
            s.search("whatsapp")
            state = "ok"
        except NeedsClearance:
            state = "clearance"
        except FetchError as e:
            state = f"fail ({str(e)[:36]})"
        except Exception as e:
            state = f"fail ({type(e).__name__})"
        print(f"{key:10s} {state:9s} {s.status}")
    print(f"\ncookie cache: {COOKIE_CACHE} "
          f"({'present' if os.path.exists(COOKIE_CACHE) else 'absent'})")
    print("modyolo's file host needs a browser-minted cf_clearance:")
    print('  python3 apk/scripts/apkdl.py save-cookie "cf_clearance=..." --ua "Mozilla/5.0 ..."')
    return 0


def main(argv) -> int:
    global _COOKIES, _UA_OVERRIDE

    ap = argparse.ArgumentParser(description="apkvision / liteapks / modyolo direct-APK resolver")
    ap.add_argument("target", nargs="*", help="app name, or <site>:<url>, or doctor / save-cookie")
    ap.add_argument("--site", default="apkvision,liteapks,modyolo", help="comma list")
    ap.add_argument("--search", metavar="Q", help="list search hits only")
    ap.add_argument("--find", metavar="Q", help="ranked hits across sites")
    ap.add_argument("--variants", action="store_true", help="list every file/variant")
    ap.add_argument("--all", action="store_true", help="resolve every variant")
    ap.add_argument("--variant", type=int, default=0, help="variant index (default 0)")
    ap.add_argument("--download", metavar="DIR", help="download the chosen file")
    ap.add_argument("--verify", action="store_true", help="Range-verify the file URL")
    ap.add_argument("--json", metavar="FILE", help="write results as JSON")
    ap.add_argument("--cookie", metavar="STR", help="Cookie header for walled hosts")
    ap.add_argument("--ua", metavar="UA", help="User-Agent the cookie was minted with")
    ap.add_argument("--cookie-file", metavar="PATH", help="read cookies from JSON")
    ap.add_argument("--timeout", type=int, default=300, help="harvest: seconds to wait")
    ap.add_argument("--headless", action="store_true", help="harvest: no window (will fail)")
    args = ap.parse_args(argv)

    sites = [s.strip() for s in args.site.split(",") if s.strip() in SITES]
    if not sites:
        print(f"unknown --site; choose from {', '.join(SITES)}", file=sys.stderr)
        return 2

    if args.cookie:
        _COOKIES = parse_cookie_string(args.cookie)
    elif args.cookie_file:
        _COOKIES = load_cookies(args.cookie_file)
        _UA_OVERRIDE = load_ua(args.cookie_file)
    else:
        _COOKIES = load_cookies()
        _UA_OVERRIDE = load_ua()
    if args.ua:
        _UA_OVERRIDE = args.ua

    if args.target and args.target[0] == "save-cookie":
        # accept the cookie either positionally or via --cookie
        rest = " ".join(args.target[1:]).strip()
        if rest:
            _COOKIES = parse_cookie_string(rest)
        if not _COOKIES:
            print('error: pass the cookie: save-cookie "cf_clearance=..."', file=sys.stderr)
            return 2
        p = save_cookies(_COOKIES, args.ua)
        print(f"saved {len(_COOKIES)} cookie(s) to {p}")
        return 0

    if args.target and args.target[0] == "doctor":
        return doctor(sites)

    if args.target and args.target[0] == "harvest":
        # headed browser, user clicks the challenge, we steal the cookie
        url = None
        for i, tok in enumerate(args.target):
            if tok.startswith("http"):
                url = tok
        return harvest(url=url, timeout=args.timeout, headed=not args.headless,
                       sites=sites)

    if args.search or args.find:
        term = args.search or args.find
        q = tokens(term)
        rows = []
        for key in sites:
            try:
                found = SITES[key].search(term)
            except (NeedsClearance, FetchError) as e:
                print(f"{key}: {e}", file=sys.stderr)
                continue
            for h in found:
                h["score"] = round(score(q, h.get("title") or "", h["slug"]), 1)
            rows.extend(found)
        rows.sort(key=lambda h: -h["score"])
        for i, h in enumerate(rows[:20], 1):
            ver = f" v{h['version']}" if h.get("version") else ""
            print(f"{i:2d}. [{h['site']:9s}] {h['title'][:60]}{ver}  [{h.get('score')}]")
            print(f"    {h['url']}")
        if not rows:
            print(f"no hits for {term!r}", file=sys.stderr)
        return 0

    if not args.target:
        ap.print_help()
        return 2

    target = " ".join(args.target)
    rel = None

    if ":" in target and target.split(":", 1)[0] in SITES:
        key, rest = target.split(":", 1)
        if re.match(r"^https?://", rest):
            pass
        elif rest.startswith("//"):
            rest = rest.lstrip("/")
        rel = SITES[key].release(rest)
    elif target.startswith("http"):
        netloc = urlparse(target).netloc
        key = ("apkvision" if netloc.endswith("apkvision.org")
               else "liteapks" if netloc.endswith("liteapks.com")
               else "modyolo" if netloc.endswith("modyolo.com") else None)
        if not key:
            print(f"no site handles {target}", file=sys.stderr)
            return 2
        rel = SITES[key].release(target)
    else:
        hits = find(target, sites)
        if not hits:
            print(f"no hits for {target!r}", file=sys.stderr)
            return 1
        best = hits[0]
        print(f"using {best['site']}: {best['title']}  (score {best['score']})", file=sys.stderr)
        rel = SITES[best["site"]].release(best["url"])

    site = SITES[rel.site]
    files = []
    for v in rel.variants:
        try:
            files.extend(site.variant_files(v, referer=rel.url))
        except NeedsClearance as e:
            print(f"  ! {e}", file=sys.stderr)
            files.append(v)
        except FetchError as e:
            print(f"  ! {e}", file=sys.stderr)
    rel.variants = files or rel.variants

    if args.variants:
        print(render_release(rel))
        return 0

    if not rel.variants:
        print("no files found", file=sys.stderr)
        return 1
    if all(v.url is None for v in rel.variants):
        print(render_release(rel), file=sys.stderr)
        note = next((v.note for v in rel.variants if v.note), "")
        print(f"\nno downloadable file for this post ({note})", file=sys.stderr)
        return 1

    if not (args.all or args.download or args.verify or args.json):
        print(render_release(rel))
        print("\n(add --verify, --all or --download DIR to fetch)")
        return 0

    picks = rel.variants if args.all else [rel.variants[min(args.variant, len(rel.variants) - 1)]]

    for i, v in enumerate(picks, 1):
        head = " ".join(b for b in (v.label or "file", v.file_type or "", v.size or "") if b)
        print(f"\n[{i}/{len(picks)}] {head}", file=sys.stderr)
        if args.verify and v.url:
            v.verified = head_info(v.url, referer=v.page or rel.url)
            info = v.verified
            if info.get("error"):
                print(f"  verify: {info.get('status')} {info['error']}", file=sys.stderr)
            else:
                print(f"  verify: HTTP {info['status']}  {human(info.get('bytes'))}  "
                      f"{info.get('type')}  resumable={info.get('resumable')}", file=sys.stderr)
        if v.url:
            print(f"  link: {v.url}", file=sys.stderr)
        if args.download and v.url:
            try:
                got = download(v, args.download, referer=v.page or rel.url)
                print(f"  saved: {got}", file=sys.stderr)
            except (FetchError, NeedsClearance) as e:
                print(f"  download failed: {e}", file=sys.stderr)

    if args.json:
        payload = {"release": {k: val for k, val in asdict(rel).items() if k != "variants"},
                   "variants": [asdict(v) for v in rel.variants]}
        json.dump(payload, open(args.json, "w"), indent=1)
        print(f"\nwrote {args.json}", file=sys.stderr)
    if not args.download:
        for v in picks:
            if v.url:
                print(v.url)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except NeedsClearance as e:
        print(f"\nclearance needed: {e}", file=sys.stderr)
        print('  python3 apk/scripts/apkdl.py save-cookie "cf_clearance=..." --ua "Mozilla/5.0 ..."',
              file=sys.stderr)
        sys.exit(3)
    except FetchError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)
