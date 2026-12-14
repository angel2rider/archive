#!/usr/bin/env python3
"""rockmods.net -> zdrive.to -> direct APK URL.  Stdlib only, no browser, no JS.

The site never serves the APK itself.  A download is a two-party handshake: a
Next.js page on rockmods.net that hands out an opaque token, and a seven-stage
ZincDrive flow that turns that token into a signed CDN link.  Both halves are
pure HTTP; every gate below was verified live (Dec 2026), not inferred.

Site layer
----------
    GET https://www.rockmods.net/apps/<slug>                 200  (~188 KB)
        -> <title>Name MOD APK v<ver> (...) - RockMods</title>
        -> <h1>Name (Feature)(Feature)</h1>
        -> one <a href="/download/<slug>?version=<ver>"> per release, newest
           first.  A post carries its own full version history; there is no
           separate "old version" post.
        -> app pages also carry itemprop-ish metadata (developer, updated,
           rating) in the RSC flight payload, but the h1 + version anchors are
           in server-rendered HTML, which is all this tool needs.

    GET https://www.rockmods.net/download/<slug>?version=<ver>   200 (~66 KB)
        -> "Choose your download link:" followed by one <a href="/file/<tok>">
           per variant, each with a label (Normal Varient / Anti Varient /
           Normal + Anti (Switchable)), an arch badge (Arm + Arm64 / Arm64 ...)
           and a size (70.0 MB).  Tokens are ~32 chars of [A-Za-z0-9_-].
           The page warns "Links expire in 15 minutes - One-time use only";
           that applies to the *generated* CDN link, not to the rockmods
           token, which re-resolves on every hit.

    GET https://www.rockmods.net/file/<tok>                   302
        -> Location: https://zdrive.to/<sharedId>             (ZincDrive)

    Apex -> www redirect: https://rockmods.net/* always 301s to
    https://www.rockmods.net/*.  Anything that does not follow the redirect
    sees a 167-byte stub, so pin the www host.

zdrive.to chain (decoded from app.obf.js / gateway.obf.js / adb-check.obf.js
and then run end to end; every counter is 10 s, three counters per file)
--------------------------------------------------------------------------
 0  GET  /<id>                        -> sets XSRF-TOKEN + zincdrive_user_session,
                                         hidden #zdForm + <meta name="csrf-token">
 1  POST /<id>            form-encoded -> "Choose Download Type" page, #freeBtn
      _token=<meta>, blocked=0|1, referer=<doc.referrer>, ec=
 2  POST /<id>/gateway/proceed  JSON  -> {"redirect_url":"/<id>/file","popup_url":null}
      X-CSRF-TOKEN: <meta of stage 1>, no body.  Products without a gateway
      step already ship #down_1Form on stage 1; the tool detects both shapes.
 3  GET  /<id>/file                   -> #down_1Form (p=down_1, method=free,
                                         _dlt, _token) + #zd-download-config
                                         {id, token, counter_time:10, ...}
 4  wait counter_time
    POST /<id>/file        #down_1   -> #down_2Form (new _dlt, new _token)
 5  wait counter_time
    POST /<id>/file        #down_2   -> final page: .btn-download + fresh
                                         #zd-download-config (fresh token)
 6  wait counter_time
    POST /<id>/file/generate          -> {"download_link": "...", "error": null}
      body: _dlt=<final config token>;  headers: X-CSRF-TOKEN=<final page
      meta>, X-Requested-With: XMLHttpRequest, Accept: application/json
 7  GET  <download_link>              -> 302 to https://s1.zincdrive.com/...
                                         ?token=...&expires=...
                                         200, application/vnd.android.package-archive

Measured on Telegram v12.10.0 N By RBMods_ROCKMODS.NET (id ZvqzlWV63aD2):
Content-Range: bytes 0-0/73536482  (70.13 MiB, site labels it 70.0 MB),
accept-ranges on the CDN, download_link expiration = capture time + 15:00 min,
signature bound to the URL, no cookies needed on the CDN hop.  Tokens rotate
server-side at every stage, so each form must be posted with the values from
the page that rendered it -- never cached across a run.

CLI
---
    python3 apk/scripts/rockmodsdl.py telegram               # search, resolve best hit
    python3 apk/scripts/rockmodsdl.py 12.10.0 telegram       # version-qualified
    python3 apk/scripts/rockmodsdl.py https://www.rockmods.net/download/telegram-mod-apk?version=12.10.0
    python3 apk/scripts/rockmodsdl.py --search telegram       # hits only
    python3 apk/scripts/rockmodsdl.py telegram --versions     # every version on the post
    python3 apk/scripts/rockmodsdl.py telegram --variants     # sibling posts
    python3 apk/scripts/rockmodsdl.py telegram --all          # every variant of newest
    python3 apk/scripts/rockmodsdl.py telegram --download downloads/ --verify
"""

from __future__ import annotations

import argparse
import gzip
import html as htmllib
import http.cookiejar
import json
import os
import re
import shutil
import sys
import time
import zlib
from dataclasses import dataclass, field, asdict
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import Request, urlopen

BASE = "https://www.rockmods.net"
ZBASE = "https://zdrive.to"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
ACCEPT_HTML = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
ACCEPT_JSON = "application/json, text/javascript, */*; q=0.01"

SLUG_RE = re.compile(r"^/(?:apps|games)/[a-z0-9][a-z0-9\-]*$")
FILE_TOKEN_RE = re.compile(r"/file/([A-Za-z0-9_\-]{16,})")
DL_LINK_RE = re.compile(r'/download/([a-z0-9\-]+)\?version=([0-9][0-9A-Za-z._\-]*)')
TITLE_RE = re.compile(r"<title[^>]*>([\s\S]*?)</title>", re.S)
H1_RE = re.compile(r"<h1[^>]*>([\s\S]*?)</h1>", re.S)


class FetchError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# plain HTML fetching (rockmods side)
# --------------------------------------------------------------------------
def fetch(url: str, referer: str | None = None, timeout: int = 30, tries: int = 3) -> str:
    """GET a page as text, handling gzip/deflate and transient failures."""
    last: Exception | None = None
    for attempt in range(tries):
        req = Request(url, headers={
            "User-Agent": UA,
            "Accept": ACCEPT_HTML,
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
    """Verify a file URL: status, byte length, MIME, resumability, filename."""
    last: int | None = None
    for method, hdrs in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        try:
            req = Request(url, method=method, headers={"User-Agent": UA, **hdrs})
            with urlopen(req, timeout=timeout) as r:
                h = r.headers
                info = {
                    "status": r.status,
                    "url": r.url,
                    "bytes": int(h.get("Content-Length") or 0),
                    "type": h.get("Content-Type"),
                    "resumable": (h.get("Accept-Ranges") or "").lower() == "bytes",
                    "filename": _cd_filename(h.get("Content-Disposition")),
                }
                if method == "GET":
                    if h.get("Content-Range"):
                        info["bytes"] = int(h["Content-Range"].split("/")[-1])
                    r.read(1)  # never pull the whole file
            return info
        except HTTPError as e:
            last = e.code
            continue
        except (URLError, TimeoutError, OSError):
            continue
    return {"status": last, "error": "unreachable" if last is None else f"HTTP {last}"}


def _cd_filename(cd: str | None) -> str | None:
    if not cd:
        return None
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd, re.I)
    return unquote(m.group(1).strip()) if m else None


def _text(fragment: str) -> str:
    s = re.sub(r"<svg[\s\S]*?</svg>", " ", fragment, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmllib.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


# --------------------------------------------------------------------------
# data model
# --------------------------------------------------------------------------
@dataclass
class Variant:
    label: str | None = None
    arch: str | None = None
    size: str | None = None
    token: str | None = None
    share_url: str | None = None
    direct: str | None = None
    verified: dict | None = None


@dataclass
class Release:
    slug: str
    kind: str = "apps"
    url: str | None = None
    title: str | None = None
    name: str | None = None
    version: str | None = None
    developer: str | None = None
    versions: list[str] = field(default_factory=list)
    variants: list[Variant] = field(default_factory=list)

    @property
    def page_url(self) -> str:
        return f"{BASE}/{self.kind}/{self.slug}"

    def download_url(self, version: str | None = None) -> str:
        v = version or self.version
        return f"{BASE}/download/{self.slug}" + (f"?version={v}" if v else "")


# --------------------------------------------------------------------------
# site layer
# --------------------------------------------------------------------------
def normalize_slug(target: str) -> tuple[str, str]:
    """Return (kind, slug) from a URL, /apps/<slug>, or a bare slug."""
    t = target.strip()
    if t.startswith("http"):
        p = urlparse(t)
        parts = [x for x in p.path.split("/") if x]
        if len(parts) >= 2 and parts[0] in ("apps", "games"):
            return parts[0], parts[1]
        if len(parts) >= 2 and parts[0] == "download":
            return "apps", parts[1]
        if len(parts) == 1:
            return "apps", parts[0]
        raise FetchError(f"cannot read a post out of {t}")
    if t.startswith("/"):
        parts = [x for x in t.split("/") if x]
        if len(parts) >= 2 and parts[0] in ("apps", "games"):
            return parts[0], parts[1]
    return "apps", t


def parse_app(html: str, kind: str, slug: str) -> Release:
    rel = Release(slug=slug, kind=kind, url=f"{BASE}/{kind}/{slug}")
    m = TITLE_RE.search(html)
    title = _text(m.group(1)) if m else None
    if title:
        rel.title = re.sub(r"\s*-\s*RockMods\s*$", "", title).strip()
        rel.name = re.sub(r"\s+MOD APK\b.*$", "", rel.title, flags=re.I).strip() or rel.title
        v = re.search(r"\bMOD APK v([0-9][0-9A-Za-z._\-]*)", rel.title, re.I)
        if v:
            rel.version = v.group(1)
    h1 = H1_RE.search(html)
    if h1 and not rel.name:
        rel.name = _text(h1.group(1))
    seen: list[str] = []
    for m in DL_LINK_RE.finditer(html):
        if m.group(2) not in seen:
            seen.append(m.group(2))
    rel.versions = seen
    if not rel.version and seen:
        rel.version = seen[0]
    return rel


def parse_variants(html: str) -> list[Variant]:
    """One <a href="/file/<tok>"> per variant, with label / arch / size."""
    out: list[Variant] = []
    for m in re.finditer(r'<a\b([^>]*)href="/file/([A-Za-z0-9_\-]{16,})"([\s\S]*?)</a>', html):
        tok, inner = m.group(2), m.group(3)
        size_m = re.search(r'class="text-xs font-normal text-zinc-300 shrink-0"[^>]*>([\s\S]*?)</span>', inner)
        arch_m = re.search(r'class="text-\[10px\][^"]*"[^>]*>([\s\S]*?)</span>', inner)
        label_m = re.search(r'class="flex items-center gap-2 font-bold text-base"[^>]*>([\s\S]*?)</span>', inner)
        out.append(Variant(
            label=_text(label_m.group(1)) if label_m else None,
            arch=_text(arch_m.group(1)) if arch_m else None,
            size=_text(size_m.group(1)) if size_m else None,
            token=tok,
            share_url=f"{ZBASE}/{tok}",  # placeholder; replaced by real 302 target
        ))
    return out


def search_hits(query: str) -> list[dict]:
    """Site search: /search?q= .  Returns [{slug,kind,url,title,desc}] in site order."""
    from urllib.parse import quote
    html = fetch(f"{BASE}/search?q={quote(query)}")
    hits: list[dict] = []
    for m in re.finditer(r'<a\b([^>]*)href="(/(?:apps|games)/[a-z0-9\-]+)"([\s\S]*?)</a>', html):
        href = m.group(2)
        if any(h["url"] == href for h in hits):
            continue
        raw = m.group(3)
        kind = href.split("/")[1]
        slug = href.split("/")[2]
        # the card's real title lives in the cover image's alt text; the visible
        # text of the card is just "View Details", so alt is the only ranking key.
        alt = re.search(r'<img[^>]+alt="([^"]{2,})"', raw)
        title = htmllib.unescape(alt.group(1)).strip() if alt else ""
        if not title:
            title = _text(raw)[:120]
        hits.append({"slug": slug, "kind": kind, "url": href, "title": title,
                     "core": _core(title), "desc": _text(raw)})
    return hits


def _norm(q: str) -> list[str]:
    q = htmllib.unescape(q).lower()
    q = re.sub(r"\b(apk|mod|premium|pro|unlocked|version|v)\b", " ", q)
    q = re.sub(r"[0-9]+(?:\.[0-9]+)+", " ", q)
    return [w for w in re.findall(r"[a-z0-9\+]+", q) if len(w) > 1]


def _core(title: str) -> str:
    """Strip feature parentheticals: 'Telegram (Premium)(Anti-Delete)' -> 'Telegram'."""
    return re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", " ", title)).strip()


def _score(q: list[str], title: str, slug: str = "") -> float:
    """Rank by coverage, then by how *precisely* the app is named.

    The site's own order is not relevance (the Telegram mod ranks 5th for
    "telegram"), and the search card carries no description text, so the only
    honest signal is the declared app name.  A title that covers the query with
    fewer extra words wins: "Telegram (Premium)(Anti-Delete)" beats
    "NAGram (Telegram Client)" even though both contain "telegram".
    """
    tt = re.findall(r"[a-z0-9\+]+", _core(title).lower())
    if not q or not tt:
        return 0.0
    hit = sum(1 for w in q if any(t.startswith(w) for t in tt))
    exact = sum(1 for w in q if w in tt)
    segs = set(re.findall(r"[a-z0-9\+]+", slug.lower()))
    in_slug = sum(1 for w in q if w in segs)
    extra = max(0, len(tt) - len(q))
    return (hit / len(q)) * 70 + (exact / len(q)) * 20 + (in_slug / len(q)) * 10 - extra


def find(query: str, limit: int = 10) -> list[dict]:
    """Search, then rank hits by title similarity (site order is not relevance)."""
    q = _norm(query)
    hits = search_hits(" ".join(q) or query)
    if not hits and q:
        hits = search_hits(q[0])
    for h in hits:
        h["score"] = round(_score(q, h["title"], h["slug"]), 1)
    hits.sort(key=lambda h: (-h["score"], len(h["title"])))
    return hits[:limit]


def listing(path: str = "apps", pages: range = range(1, 2), sort: str = "updated") -> list[str]:
    """Discovery: /apps?sort=updated, paginated by ?page=N."""
    seen: list[str] = []
    for n in pages:
        q = f"?sort={sort}" if sort else "?"
        q += ("" if n == 1 else "") + ("" if n == 1 else "")
        url = f"{BASE}/{path}" + (f"?sort={sort}" if sort else "?") + (f"&page={n}" if n > 1 else "")
        html = fetch(url)
        for m in re.finditer(r'href="(/(?:apps|games)/[a-z0-9\-]+)"', html):
            if m.group(1) not in seen:
                seen.append(m.group(1))
        time.sleep(0.4)
    return seen


# --------------------------------------------------------------------------
# zdrive.to resolver
# --------------------------------------------------------------------------
class Zinc:
    """Cookie-bound, stateful walk through the seven-stage ZincDrive flow."""

    def __init__(self, verbose: bool = True, pause: float | None = None):
        self.cj = http.cookiejar.CookieJar()
        self.op = urllib_opener(self.cj)
        self.verbose = verbose
        self.pause = pause  # force a counter value, else use the page's own
        self.stages: list[dict] = []

    def log(self, *a):
        if self.verbose:
            print(*a, file=sys.stderr)

    # -- http --------------------------------------------------------------
    def req(self, url, data=None, headers=None, method=None, referer=None, timeout=40):
        h = {
            "User-Agent": UA,
            "Accept": ACCEPT_HTML,
            "Accept-Language": "en-US,en;q=0.9",
        }
        if referer:
            h["Referer"] = referer
        if headers:
            h.update(headers)
        if data is not None and not isinstance(data, bytes):
            from urllib.parse import urlencode
            data = urlencode(data).encode()
            h.setdefault("Content-Type", "application/x-www-form-urlencoded")
        r = Request(url, data=data, headers=h, method=method)
        try:
            resp = self.op.open(r, timeout=timeout)
            return resp.status, resp.headers, resp.read()
        except HTTPError as e:
            return e.code, e.headers, e.read()

    # -- html helpers ------------------------------------------------------
    @staticmethod
    def meta_tok(html: str) -> str | None:
        m = re.search(r'<meta name="c' + r'srf-token" content="([^"]+)"', html)
        return m.group(1) if m else None

    @staticmethod
    def config(html: str) -> dict | None:
        m = re.search(r'<script type="application/json" id="zd-download-config">([\s\S]*?)</script>', html)
        if not m:
            return None
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            return None

    @staticmethod
    def form(html: str, fid: str) -> dict | None:
        m = re.search(r'<form[^>]*id="%s"[^>]*action="([^"]*)"[^>]*>([\s\S]*?)</form>' % re.escape(fid), html)
        if not m:
            return None
        fields: dict[str, str] = {}
        for inp in re.finditer(r"<input\s+([^>]*?)/?>", m.group(2)):
            a = dict(re.findall(r'([\w:]+)="([^"]*)"', inp.group(1)))
            if a.get("name") is not None:
                fields[a["name"]] = a.get("value", "")
        return {"action": m.group(1), "fields": fields}

    def wait(self, page_cfg: dict | None):
        n = self.pause if self.pause is not None else (page_cfg or {}).get("counter_time", 10)
        n = float(n or 10)
        if n > 0:
            self.log(f"    ... counter {n:.0f}s")
            time.sleep(n + 0.5)

    # -- the walk ----------------------------------------------------------
    def resolve(self, share_url: str) -> dict:
        p = urlparse(share_url)
        fid = [x for x in p.path.split("/") if x][0]
        base = f"{ZBASE}/{fid}"
        rec = {"id": fid, "share_url": share_url}

        # 0 - share page
        st, _, raw = self.req(share_url)
        html = raw.decode("utf-8", "replace")
        tok = self.meta_tok(html)
        self.stages.append({"stage": 0, "status": st, "len": len(html), "tok": bool(tok)})
        if not tok:
            raise FetchError(f"stage 0: no meta token on {share_url} (HTTP {st})")

        # 1 - submit the gate form
        zf = self.form(html, "zdForm") or {"action": "/" + fid, "fields": {}}
        fields = dict(zf["fields"])
        fields.update(_token=tok, blocked="0", referer="", ec="")
        st, _, raw = self.req(urljoin(base, zf["action"]), fields, referer=share_url)
        html = raw.decode("utf-8", "replace")
        self.stages.append({"stage": 1, "status": st, "len": len(html),
                            "freeBtn": "freeBtn" in html})
        if st >= 400:
            raise FetchError(f"stage 1 rejected: HTTP {st}: {_text(html)[:200]}")

        # 2 - gateway (only when the gate form did not already yield down_1)
        cfg = self.config(html)
        if "down_1Form" not in html:
            tok1 = self.meta_tok(html)
            if not tok1:
                raise FetchError("stage 2: no meta token to authorise gateway")
            st, _, raw = self.req(
                f"{base}/gateway/proceed", None,
                {"Content-Type": "application/json", "X-CSRF-TOKEN": tok1,
                 "Accept": ACCEPT_JSON, "X-Requested-With": "XMLHttpRequest"},
                method="POST", referer=base,
            )
            body = raw.decode("utf-8", "replace")
            self.stages.append({"stage": 2, "status": st, "body": body[:200]})
            if st >= 400:
                raise FetchError(f"stage 2 gateway rejected: HTTP {st}: {body[:200]}")
            try:
                gw = json.loads(body)
            except json.JSONDecodeError:
                gw = {}
            red = gw.get("redirect_url") or gw.get("form_action")
            if not red:
                raise FetchError(f"stage 2: gateway returned no redirect: {body[:200]}")
            file_url = red if red.startswith("http") else ZBASE + red
        else:
            file_url = base

        # 3 - /file
        st, _, raw = self.req(file_url, referer=base)
        html = raw.decode("utf-8", "replace")
        cfg = self.config(html) or cfg
        self.stages.append({"stage": 3, "status": st, "len": len(html),
                            "counter": (cfg or {}).get("counter_time")})
        # 4/5 - down_1 -> down_2, each behind its own counter
        for want, next_id in (("down_1Form", "down_2Form"), ("down_2Form", None)):
            form = self.form(html, want)
            if not form:
                break
            self.wait(cfg)
            st, _, raw = self.req(urljoin(base, form["action"]), form["fields"], referer=file_url)
            html = raw.decode("utf-8", "replace")
            self.stages.append({"stage": 4 if want == "down_1Form" else 5,
                                "status": st, "len": len(html), "cfg": bool(cfg),
                                "counter": (cfg or {}).get("counter_time"),
                                "nextForm": next_id in html if next_id else None})
            if st >= 400:
                raise FetchError(f"{want} rejected: HTTP {st}: {_text(html)[:200]}")
            cfg = self.config(html) or cfg

        if "btn-download" not in html and not self.config(html):
            if os.environ.get("ROCKMODS_DEBUG"):
                print(f"STAGE5_HTML_BEGIN {base}", flush=True)
                print(html, flush=True)
                print("STAGE5_HTML_END", flush=True)
            snippet = _text(html)[:300].replace("\n", " ")
            raise FetchError(f"stage 5: final page not reached (no download button) "
                             f"[HTTP {st}, {len(html)} B] stages={json.dumps(self.stages[-4:])} "
                             f"{snippet}")

        # 6 - generate
        cfg = self.config(html) or cfg
        tok_f = self.meta_tok(html)
        if not cfg or not cfg.get("token"):
            raise FetchError("stage 6: final page carried no download token")
        self.wait(cfg)
        gen_url = f"{ZBASE}/{cfg.get('id', fid)}/file/generate"
        from urllib.parse import urlencode
        data = urlencode({"_dlt": cfg["token"]}).encode()
        hdrs = {"X-CSRF-TOKEN": tok_f or "", "Content-Type": "application/x-www-form-urlencoded",
                "Accept": ACCEPT_JSON, "X-Requested-With": "XMLHttpRequest", "Referer": file_url}
        st, _, raw = self.req(gen_url, data, hdrs)
        body = raw.decode("utf-8", "replace")
        if st in (419, 403):  # session rotated: retry once with Origin
            hdrs["Origin"] = ZBASE
            st, _, raw = self.req(gen_url, data, hdrs)
            body = raw.decode("utf-8", "replace")
        self.stages.append({"stage": 6, "status": st, "body": body[:300]})
        if st >= 400:
            raise FetchError(f"stage 6 generate rejected: HTTP {st}: {body[:300]}")
        try:
            j = json.loads(body)
        except json.JSONDecodeError:
            raise FetchError(f"stage 6: non-JSON generate response: {body[:300]}")
        link = j.get("download_link")
        if not link:
            raise FetchError(f"stage 6: no download_link (error={j.get('error')!r})")
        rec["download_link"] = link
        rec["error"] = j.get("error")
        rec["expiration"] = _expiry(link)
        rec["stages"] = self.stages
        return rec


def urllib_opener(cj: http.cookiejar.CookieJar):
    import urllib.request
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def _expiry(link: str) -> int | None:
    from urllib.parse import parse_qs
    qs = parse_qs(urlparse(link).query)
    for k in ("expiration", "expires"):
        if k in qs:
            try:
                return int(qs[k][0])
            except ValueError:
                pass
    return None


def human(n: int | None) -> str:
    if not n:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n / 1:.0f} {unit}" if False else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def resolve_token(token: str, verbose: bool = True) -> tuple[str, dict]:
    """Resolve a rockmods /file/<token> to its direct CDN link (3 counters)."""
    share = resolve_share(token)
    z = Zinc(verbose=verbose)
    rec = z.resolve(share)
    return rec["download_link"], rec


def resolve_share(token: str) -> str:
    """Follow /file/<tok> -> https://zdrive.to/<id> without a browser."""
    req = Request(f"{BASE}/file/{token}", headers={"User-Agent": UA}, method="GET")

    class NoRedirect(__import__("urllib.request", fromlist=["HTTPRedirectHandler"]).HTTPRedirectHandler):
        def redirect_request(self, *_a, **_k):
            return None

    op = __import__("urllib.request", fromlist=["build_opener"]).build_opener(NoRedirect)
    try:
        r = op.open(req, timeout=30)
        loc = r.headers.get("Location")
        r.read()
    except HTTPError as e:
        loc = e.headers.get("Location") if hasattr(e, "headers") else None
    if not loc:
        raise FetchError(f"/file/{token} did not redirect to a share page")
    return loc


def download(url: str, dest: str, name: str | None = None) -> str:
    os.makedirs(dest, exist_ok=True)
    info = head_info(url)
    name = name or info.get("filename") or "rockmods_download.bin"
    path = os.path.join(dest, re.sub(r'[\\/:*?"<>|]', "_", name))
    tmp = path + ".part"
    req = Request(url, headers={"User-Agent": UA})
    total = 0
    with urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        want = int(r.headers.get("Content-Length") or 0)
        last = 0.0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            total += len(chunk)
            now = time.time()
            if now - last > 1.5:
                last = now
                pct = f"{total * 100 / want:.0f}%" if want else human(total)
                print(f"\r  {human(total)}" + (f" / {human(want)}  {pct}" if want else ""), end="", file=sys.stderr)
    print(file=sys.stderr)
    os.replace(tmp, path)
    return path


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------
def render_release(rel: Release) -> str:
    lines = [f"{rel.name or rel.slug}  v{rel.version or '?'}",
             f"  post    {rel.url}"]
    if rel.versions:
        lines.append(f"  versions {', '.join(rel.versions)}")
    if rel.variants:
        lines.append("  variants")
        for v in rel.variants:
            bits = [b for b in (v.label, v.arch, v.size) if b]
            lines.append(f"    - {' | '.join(bits) or 'variant'}  -> /file/{v.token}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="rockmods.net direct-APK resolver (zdrive.to chain)")
    ap.add_argument("target", nargs="*", help="slug, /apps/<slug>, download URL, or a search phrase")
    ap.add_argument("--search", metavar="Q", help="list site-search hits only")
    ap.add_argument("--find", metavar="Q", help="rank search hits by title similarity")
    ap.add_argument("--list", metavar="PATH", help="discovery: apps|games[:sort]")
    ap.add_argument("--pages", default="1", help="page range, e.g. 1-3")
    ap.add_argument("--versions", action="store_true", help="list every version on the post")
    ap.add_argument("--all-versions", action="store_true", help="resolve every version (slow)")
    ap.add_argument("--variants", action="store_true", help="help: sibling posts for the same app")
    ap.add_argument("--all", action="store_true", help="resolve every variant of the chosen release")
    ap.add_argument("--variant", type=int, default=0, help="variant index to resolve (default 0)")
    ap.add_argument("--download", metavar="DIR", help="download the resolved APK here")
    ap.add_argument("--verify", action="store_true", help="HEAD the resolved URL")
    ap.add_argument("--json", metavar="FILE", help="write results as JSON")
    ap.add_argument("--fast", action="store_true", help="skip the 10 s counters (will fail; debug only)")
    args = ap.parse_args(argv)

    if args.list:
        path, _, sort = args.list.partition(":")
        a, _, b = args.pages.partition("-")
        pages = range(int(a), int(b or a) + 1)
        found = listing(path or "apps", pages, sort or "updated")
        print("\n".join(BASE + u for u in found))
        return 0

    if args.search or args.find:
        q = args.search or args.find
        hits = search_hits(q) if args.search else find(q)
        for i, h in enumerate(hits, 1):
            score = f"  [{h['score']}]" if "score" in h else ""
            print(f"{i:2d}. {h['title'][:80]}{score}\n    {BASE}{h['url']}")
        return 0

    if not args.target:
        ap.print_help()
        return 2
    target = " ".join(args.target)

    # a download URL resolves straight to variants; otherwise search / slug
    version = None
    if target.startswith("http") and "/download/" in target:
        p = urlparse(target)
        slug = [x for x in p.path.split("/") if x][-1]
        from urllib.parse import parse_qs
        version = (parse_qs(p.query).get("version") or [None])[0]
        kind, slug = "apps", slug
        rel = Release(slug=slug, kind=kind, url=f"{BASE}/apps/{slug}")
        html = fetch(target)
    elif SLUG_RE.match("/" + target.strip("/")) or "/" in target.strip("/") or "." not in target:
        kind, slug = normalize_slug(target)
        try:
            html = fetch(f"{BASE}/{kind}/{slug}")
            rel = parse_app(html, kind, slug)
        except FetchError:
            hits = find(target)
            if not hits:
                print(f"nothing found for {target!r}", file=sys.stderr)
                return 1
            print(f"no post {slug!r}; best search hit: {hits[0]['title']}", file=sys.stderr)
            kind, slug = hits[0]["kind"], hits[0]["slug"]
            rel = parse_app(fetch(f"{BASE}/{kind}/{slug}"), kind, slug)
    else:
        # free-text query, possibly with a version token
        m = re.search(r"\b(\d+(?:\.\d+)+)\b", target)
        if m:
            version = m.group(1)
            target = target.replace(version, " ")
        hits = find(target)
        if not hits:
            print(f"no search hits for {target!r}", file=sys.stderr)
            return 1
        top = hits[0]
        kind, slug = top["kind"], top["slug"]
        rel = parse_app(fetch(f"{BASE}/{kind}/{slug}"), kind, slug)
        if version and version not in rel.versions:
            print(f"note: v{version} not on {rel.slug}; it has {', '.join(rel.versions)}", file=sys.stderr)
            version = None

    if args.variants:
        hits = find(rel.name or rel.slug, limit=12)
        print(f"sibling posts for {rel.name!r}:")
        for h in hits:
            if h["slug"] != rel.slug:
                print(f"  {BASE}{h['url']}   {h['title'][:70]}")
        return 0

    if args.versions:
        rows = rel.versions or ([rel.version] if rel.version else [])
        print(f"{rel.name}  ({rel.slug})  {len(rows)} version(s)")
        for v in rows:
            d = fetch(rel.download_url(v))
            vs = parse_variants(d)
            head = ", ".join(f"{x.label or 'variant'} {x.size or ''}".strip() for x in vs[:4])
            print(f"  v{v:12s} {len(vs)} variant(s)  {head}")
            time.sleep(0.3)
        return 0

    page_url = rel.download_url(version) if version else rel.download_url()
    html = fetch(page_url)
    variants = parse_variants(html)
    rel.variants = variants
    if version:
        rel.version = version
    print(render_release(rel))

    if not variants:
        print("no /file/ tokens on the download page", file=sys.stderr)
        return 1
    if not (args.all or args.download or args.verify or args.json):
        print("\n(add --verify, --all or --download DIR to resolve the zdrive chain)")
        return 0

    picks = variants if args.all else [variants[args.variant]]
    z = Zinc(verbose=True, pause=0 if args.fast else None)
    results = []
    for i, v in enumerate(picks):
        print(f"\n[{i + 1}/{len(picks)}] {v.label or 'variant'} {v.size or ''}".rstrip(), file=sys.stderr)
        share = resolve_share(v.token or "")
        v.share_url = share
        try:
            rec = z.resolve(share)
        except FetchError as e:
            print(f"  failed: {e}", file=sys.stderr)
            results.append({"variant": asdict(v), "error": str(e)})
            continue
        v.direct = rec["download_link"]
        if args.verify:
            info = head_info(v.direct)
            v.verified = info
            print(f"  verify: HTTP {info.get('status')}  {human(info.get('bytes'))}  "
                  f"{info.get('type')}  resumable={info.get('resumable')}", file=sys.stderr)
        print(f"  link: {v.direct}", file=sys.stderr)
        results.append({"variant": asdict(v), "expiration": rec.get("expiration")})
        if args.download:
            got = download(v.direct, args.download, v.verified.get("filename") if v.verified else None)
            print(f"  saved: {got}", file=sys.stderr)

    if args.json:
        with open(args.json, "w") as f:
            json.dump({"release": {k: v for k, v in asdict(rel).items() if k != "variants"},
                       "variants": [asdict(v) for v in variants],
                       "results": results}, f, indent=1)
        print(f"\nwrote {args.json}", file=sys.stderr)
    if not args.download:
        for v in picks:
            if v.direct:
                print(v.direct)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except FetchError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)
