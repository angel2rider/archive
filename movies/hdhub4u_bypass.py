#!/usr/bin/env python3
"""
HDHub4u Download Bypass Script
==============================
Skips every timer and redirect on HDHub4u movie download pages and resolves
the final direct download links (Cloudflare R2 / Pixeldrain / etc).

The chain on the site:
    movie page  ->  hubdrive.blog / hubcdn.club / greenmotors.club
                ->  hubcloud.mov/drive/<id>        (timer: "Please Wait While Page is loading")
                ->  gamerxyt.com/hubcloud.php?...  (timer: "Generate Direct Download Link")
                ->  final direct links             (R2 presigned, Pixeldrain, ...)

This script talks to those same endpoints directly, so no timer ever runs.
Obfuscated greenmotors handles are decoded client-side (scripts/gmdecrypt.py)
to their hub or HUBLinks page first; only when that fails does it fall back
to searching the public HUBLinks archive (hblinks.lol).

Usage:
    python3 hdhub4u_bypass.py -l <movie-url>                 # list qualities + direct links
    python3 hdhub4u_bypass.py <movie-url> -q 4K               # resolve one quality
    python3 hdhub4u_bypass.py -i <movie-url>                  # interactive
    python3 hdhub4u_bypass.py -b <hubdrive-or-hubcloud-url>   # resolve one server link
    python3 hdhub4u_bypass.py <movie-url> -q 4K -d            # resolve and download

Requirements: pip install requests   (optional: curl-cffi for Chrome TLS fingerprint)
"""

import os
import re
import sys
import json
import argparse
import subprocess
import shutil
from difflib import SequenceMatcher
from html import unescape as html_unescape
from urllib.parse import urlparse, parse_qs, quote, unquote

try:
    import curl_cffi.requests as requests
    CURL_CFFI = True
except ImportError:
    import requests
    CURL_CFFI = False

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

HBLINKS_API = "https://hblinks.lol/wp-json/wp/v2/search"


class HDHub4u:
    def __init__(self, output_dir="./downloads", verbose=False):
        self.output_dir = os.path.abspath(output_dir)
        self.verbose = verbose
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA})
        os.makedirs(self.output_dir, exist_ok=True)

    # ------------------------------------------------------------------ http
    def get(self, url, referer=None, allow_redirects=True, origin=None):
        headers = {}
        if referer:
            headers["Referer"] = referer
        if origin:
            headers["Origin"] = origin
        try:
            if CURL_CFFI:
                r = self.session.get(url, headers=headers, impersonate="chrome120",
                                     timeout=30, allow_redirects=allow_redirects)
            else:
                r = self.session.get(url, headers=headers, timeout=30,
                                     allow_redirects=allow_redirects)
            if self.verbose:
                print(f"    GET {url[:90]} -> {r.status_code}")
            return r
        except Exception as e:
            print(f"[!] GET failed: {url[:90]}: {e}")
            return None

    def search_hblinks(self, query, per_page=40):
        """Search the HUBLinks WordPress API. Returns [{title, url}]."""
        r = self.get(f"{HBLINKS_API}?search={quote(query)}&per_page={per_page}")
        if not r or r.status_code != 200:
            return []
        try:
            return [{"title": i.get("title", ""), "url": i.get("url", "")}
                    for i in r.json() if i.get("url")]
        except Exception:
            return []

    # ------------------------------------------------------- movie page parse
    def parse_movie_page(self, movie_url):
        r = self.get(movie_url)
        if not r:
            return None, []
        html = r.text

        title = ""
        m = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.S)
        if m:
            title = clean_text(m.group(1))
        if not title:
            m = re.search(r'<title>(.*?)</title>', html, re.S)
            title = clean_text(m.group(1)) if m else ""

        options = []
        for m in re.finditer(r'<a\s+([^>]*?)href="([^"]+)"([^>]*)>(.*?)</a>', html, re.S):
            href = m.group(2)
            label = clean_text(m.group(4))
            if not re.search(r'\d{3,4}p|4K|2160p', label, re.I):
                continue
            host = urlparse(href).netloc
            if not any(s in host for s in
                       ("hubdrive", "hubcdn", "greenmotors", "hubcloud", "gamerxyt")):
                continue
            if any(o["href"] == href for o in options):
                continue
            options.append({"label": label, "href": href, "server": host})
        return title, options

    # ------------------------------------------------------------ chain steps
    def _find(self, pattern, text):
        m = re.search(pattern, text)
        if not m:
            return None
        return m.group(1) if m.groups() else m.group(0)

    def hubdrive_to_hubcloud(self, file_url):
        r = self.get(file_url)
        if not r:
            return None
        return self._find(r'https://hubcloud\.[a-z]+/drive/[a-zA-Z0-9]+', r.text)

    def hubcloud_info(self, hubcloud_url):
        """Return (generate_url, size_bytes) parsed from a hubcloud page."""
        r = self.get(hubcloud_url)
        if not r:
            return None, None
        gen = self._find(r'https://gamerxyt\.com/hubcloud\.php\?[^"\']+', r.text)
        if not gen and ("r2.cloudflarestorage" in r.text or "pixeldrain" in r.text):
            gen = hubcloud_url
        return gen, parse_hubcloud_size(r.text)

    def extract_final_links(self, html):
        """Pull every download anchor out of a gamerxyt page."""
        links = []
        for m in re.finditer(r'<a\s+((?:(?!</a>).)*?)>(.*?)</a>', html, re.S | re.I):
            attrs, inner = m.group(1), m.group(2)
            href = re.search(r'href="([^"]+)"', attrs)
            if not href:
                continue
            url = html_unescape(href.group(1)).strip()
            if url.startswith("javascript") or is_decoy(url):
                continue
            u = normalize_host_url(url)
            p = urlparse(u)
            # A bare host root (e.g. the "link" anchor -> https://snvhost.com/)
            # is a homepage, never a file. Keep query-carrying roots: the
            # hubcloud interstitials look like https://pixel.hubcloud.mov/?id=...
            if p.path in ("", "/") and not p.query:
                continue
            text = clean_text(inner)
            name = re.search(r'Download\s*\[([^\]]+)\]', text, re.I)
            links.append({"name": (name.group(1).strip() if name
                                   else text[:40] or "link"),
                          "url": u})
        return links

    def resolve_final(self, hubcloud_url):
        """Full chain: hubcloud page -> gamerxyt -> confirmed final links."""
        gen, _ = self.hubcloud_info(hubcloud_url)
        return self.resolve_gen(gen, hubcloud_url)

    def resolve_gen(self, gen, referer):
        if not gen:
            return []
        r = self.get(gen) if gen == referer else self.get(gen, referer=referer)
        if not r:
            return []
        return self.expand_links(self.extract_final_links(r.text))

    def expand_links(self, links):
        """Follow interstitial mirrors (PixelServer / 10Gbps) to the real file."""
        out, seen, checked = [], set(), {}
        for l in links:
            urls = ([x["url"] for x in self.follow_interstitial(l["url"])]
                    if is_interstitial(l["url"]) else [l["url"]])
            for u in urls:
                if u in seen:
                    continue
                if "pixeldrain" in u:
                    if u not in checked:
                        checked[u] = not self.mirror_dead(u)
                    if not checked[u]:
                        continue
                seen.add(u)
                out.append({"name": l["name"], "url": u})
        return out

    def mirror_dead(self, url):
        """True only for a DEFINITIVE dead mirror (404/410).

        gamerxyt renders the SAME expired-token pixeldrain placeholder
        (/u/negn6f -> /api/file/negn6f?download) on every quality of every
        title; it answers 404 and must not be offered as a mirror. A ranged
        GET is the check byteverify uses; transient errors (429/5xx/timeout)
        keep the link instead of hiding a real file.
        """
        headers = {"Range": "bytes=0-0", "User-Agent": UA}
        try:
            if CURL_CFFI:
                r = self.session.get(url, headers=headers, timeout=20,
                                     allow_redirects=True, impersonate="chrome120")
            else:
                r = self.session.get(url, headers=headers, timeout=20,
                                     allow_redirects=True)
            return r is not None and r.status_code in (404, 410)
        except Exception:
            return False

    def follow_interstitial(self, url):
        """The 10Gbps/PixelServer hop carries the real file URL.

        It 302s to a generator page whose ?link= parameter is the file, and
        the page HTML assigns that same parameter to its download button.
        """
        r = self.get(url)
        if not r:
            return []
        raw = list(parse_qs(urlparse(r.url).query).get("link") or [])
        raw += re.findall(r'https?://[^"\'<>\s]+', html_unescape(r.text))
        out, seen = [], set()
        for link in raw:
            u = normalize_host_url(link.rstrip(",);"))
            if u in seen or is_decoy(u) or not is_file_host(u):
                continue
            seen.add(u)
            out.append({"name": "interstitial", "url": u})
        return out

    def extract_page_file_links(self, html):
        """Direct file links embedded in a landing page (pixeldrain, GDrive...)."""
        out, seen = [], set()
        for m in re.finditer(r'https?://[^"\'<>\s]+', html_unescape(html or "")):
            u = normalize_host_url(m.group(0).rstrip(",);"))
            if u in seen or is_decoy(u) or not is_file_host(u):
                continue
            seen.add(u)
            out.append({"name": "direct", "url": u})
        return out

    def hubcdn_to_hubcloud(self, file_url):
        """hubcdn.club may hide the hubcloud link behind a JS redirect; unfollow it."""
        r = self.get(file_url)
        if r:
            hub = self._find(r'https://hubcloud\.[a-z]+/drive/[a-zA-Z0-9]+', r.text)
            if hub:
                return hub
        return None

    # -------------------------------------------------------- quality matcher
    def rank_archives(self, movie_title, label, cache):
        """Rank HUBLinks archive pages for a quality label, best first."""
        if movie_title not in cache:
            cache[movie_title] = self.search_hblinks(normalize_title(movie_title))
        candidates = cache[movie_title]
        if not candidates:
            return []

        want_res = quality_res(label)          # '2160', '1080', '720', '480'
        want_10bit = "10bit" in label.lower()
        want_x264 = "x264" in label.lower()

        scored = []
        for c in candidates:
            if not title_matches(movie_title, c["title"]):
                continue
            t = c["title"].lower()
            res = quality_res(t)
            if want_res and res and res != want_res:
                continue
            score = 0
            if want_res and res == want_res:
                score += 10
            if want_10bit and "10bit" in t:
                score += 5
            if not want_10bit and "10bit" not in t:
                score += 2
            if want_x264 and "10bit" not in t:
                score += 3
            if not want_x264 and "10bit" in t and not want_10bit:
                score -= 1
            scored.append((score, c))
        if not scored:
            return []
        scored.sort(key=lambda x: x[0], reverse=True)
        return [c for s, c in scored if s > 0]

    def match_archive(self, movie_title, label, cache):
        """Best HUBLinks archive page for this quality label (or None)."""
        ranked = self.rank_archives(movie_title, label, cache)
        return ranked[0] if ranked else None

    def archive_to_hubcloud(self, archive_url):
        r = self.get(archive_url)
        if not r:
            return None
        hub = self._find(r'https://hubcloud\.[a-z]+/drive/[a-zA-Z0-9]+', r.text)
        if hub:
            return hub
        # newer archive pages link through hubdrive instead of hubcloud
        m = re.search(r'href="(https?://hubdrive\.[a-z.]+/file/[^"]+)"', r.text)
        if m:
            return self.hubdrive_to_hubcloud(m.group(1))
        return None

    def resolve_via_archive(self, movie_title, label, cache):
        """Resolve an obfuscated link: archive -> hubcloud -> final, size-verified.

        The movie label carries the expected size (e.g. "[1.3GB]") and every
        hubcloud page shows the real size, so we can confirm we picked the
        right mirror page instead of trusting the title alone.
        """
        ranked = self.rank_archives(movie_title, label, cache)
        if not ranked:
            return None, []
        expected = parse_size_label(label)
        fallback = None
        for cand in ranked[:5]:
            hub = self.archive_to_hubcloud(cand["url"])
            if not hub:
                continue
            gen, size = self.hubcloud_info(hub)
            if not gen:
                continue
            if fallback is None:
                fallback = (cand, gen, hub)
            if expected and size:
                diff = abs(size - expected) / expected
                if diff <= 0.20:
                    return f"archive:{cand['title']}", self.resolve_gen(gen, hub)
        if fallback:
            cand, gen, hub = fallback
            return f"archive:{cand['title']}", self.resolve_gen(gen, hub)
        return None, []

    # --------------------------------------------------------------- resolve
    def resolve_option(self, movie_title, opt, cache):
        """Return (method, final_links) for one movie-page option."""
        href = opt["href"]
        host = opt["server"]

        if "hubdrive.blog" in host or "hubdrive." in host:
            hub = self.hubdrive_to_hubcloud(href)
            if hub:
                return "hubdrive", self.resolve_final(hub)
            page = self.get(href)
            direct = self.extract_page_file_links(page.text) if page else []
            if direct:
                return "hubdrive-direct", self.expand_links(direct)

        if "hubcloud" in host:
            return "hubcloud", self.resolve_final(href)

        if "hubcdn" in host:
            hub = self.hubcdn_to_hubcloud(href)
            if hub:
                return "hubcdn", self.resolve_final(hub)
            page = self.get(href)
            direct = self.extract_page_file_links(page.text) if page else []
            if direct:
                return "hubcdn-direct", self.expand_links(direct)

        if "greenmotors" in host:
            # the ?id= blob decodes client-side (scripts/gmdecrypt.py), so the
            # hub page can be reached without ever running the timer
            dest = None
            try:
                dest = _gmdecode(href)
            except Exception:
                dest = None
            if dest:
                if "hblinks." in dest or "/archives/" in dest:
                    hub = self.archive_to_hubcloud(dest)
                    if hub:
                        return "greenmotors", self.resolve_final(hub)
                if "hubcloud" in dest:
                    return "greenmotors", self.resolve_final(dest)
                hub = (self.hubdrive_to_hubcloud(dest)
                       if "hubdrive" in dest else None)
                if hub:
                    return "greenmotors", self.resolve_final(hub)
                page = self.get(dest)
                direct = self.extract_page_file_links(page.text) if page else []
                if direct:
                    return "greenmotors-direct", self.expand_links(direct)

        # anything unresolved -> HUBLinks archive
        return self.resolve_via_archive(movie_title, opt["label"], cache)

    # -------------------------------------------------------------- download
    def download(self, url, filename=None, referer=None, extra_urls=None):
        """Download with aria2c (16 connections per server, split across
        every mirror of the same file passed in extra_urls), else curl."""
        if not filename:
            filename = filename_from_response(url)
        dest = os.path.join(self.output_dir, filename)

        if shutil.which("aria2c"):
            cmd = ["aria2c", "-x", "16", "--max-connection-per-server", "16",
                   "--split", "32", "--min-split-size", "1M",
                   "-k", "1M", "--continue=true", "--auto-file-renaming=false",
                   "--file-allocation=none", "--max-tries=5",
                   "--connect-timeout", "10", "--timeout", "30",
                   "-d", self.output_dir, "-o", filename,
                   "--referer=" + (referer or url)]
            cmd.append(url)
            for u in (extra_urls or []):
                if u != url:
                    cmd.append(u)
            return subprocess.call(cmd) == 0

        cmd = ["curl", "-L", "-C", "-", "--retry", "5", "--retry-delay", "3",
               "-o", dest, url]
        if referer:
            cmd[1:1] = ["-e", referer]
        return subprocess.call(cmd) == 0


# ---------------------------------------------------------------- helpers
def clean_text(s):
    s = re.sub(r'<[^>]+>', ' ', s or '')
    s = (s.replace('&#038;', '&').replace('&amp;', '&')
          .replace('&#8211;', '-').replace('&#8217;', "'")
          .replace('\u200b', ' '))
    return re.sub(r'\s+', ' ', s).strip()


def normalize_title(title):
    t = re.sub(r'\b(www\.)?hdhub4u\.[a-z]+\b', '', title, flags=re.I)
    t = re.sub(r'&#x[0-9a-fA-F]+;', ' ', t)
    t = re.split(r'\[', t)[0]
    t = re.sub(r'\b(WEB-DL|WEBRip|DS4K|HDRip|BluRay|HDTC|Full Movie)\b', '', t, flags=re.I)
    t = re.sub(r'\s+', ' ', t).strip()
    m = re.search(r'^(.+?\b(?:19|20)\d{2})', t)
    if m:
        t = m.group(1)
        # drop a dangling "(YYYY" left by the cut, then any stray "( "
        t = re.sub(r'\s*\((?:19|20)\d{2}\s*$', '', t)
    t = re.sub(r'\s*\(\s*$', '', t)
    t = re.sub(r'[\s(\-:]+$', '', t)
    return t


# hosts that can serve the actual file bytes (or a redirect to them)
FILE_HOST_HINTS = ("r2.cloudflarestorage.com", "r2.dev", "workers.dev",
                   "googleusercontent.com", "drive.google.com", "pixeldrain",
                   "fuckingfast.co", "t3dl.php")

# links that are UI/navigation, never the file
DECOY_HINTS = ("t.me/", "telegram", "tinyurl.com", "hubcloud.fans",
               "hdhub4u.ms", "/drive/admin", "one.one.one.one",
               "google.com/search", "youtube.com", "youtu.be",
               "hubcloud.mov/tg/")


def _gmdecode(href):
    """Decode a greenmotors handle with scripts/gmdecrypt.py (static cipher)."""
    scripts = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import gmdecrypt
    return gmdecrypt.decode(href)


def is_interstitial(url):
    """PixelServer/10Gbps-style hubcloud.mov landing pages (not /drive/)."""
    p = urlparse(url)
    return p.netloc.endswith("hubcloud.mov") and not p.path.startswith("/drive")


def is_file_host(url):
    return any(k in url for k in FILE_HOST_HINTS)


def is_decoy(url):
    return any(k in url.lower() for k in DECOY_HINTS)


def normalize_host_url(url):
    """pixeldrain /u/<id> -> API file URL; Google Drive view -> direct download."""
    m = re.search(r'pixeldrain\.(?:dev|com)/u/([A-Za-z0-9]+)', url)
    if m:
        return f"https://pixeldrain.dev/api/file/{m.group(1)}?download"
    m = re.search(r'drive\.google\.com/file/d/([A-Za-z0-9_-]+)', url)
    if m:
        return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    return url


def title_matches(query, candidate, threshold=0.8):
    """Loose same-film check: name similarity plus year agreement.

    The archive search is fuzzy ('Fighter 2024' also hits 'Street Fighter
    (2026)'), and picking by quality alone once offered the wrong film.
    """
    q, c = normalize_title(query).lower(), normalize_title(candidate).lower()
    if not q or not c:
        return False
    qy = re.search(r'\b(19|20)\d{2}\b', query or "")
    cy = re.search(r'\b(19|20)\d{2}\b', candidate or "")
    if qy and cy and qy.group(0) != cy.group(0):
        return False
    return SequenceMatcher(None, q, c).ratio() >= threshold


def quality_res(text):
    t = text.lower()
    if re.search(r'2160', t):
        return '2160'
    # standalone "4k" but not the "4K" inside "DS4K"
    if re.search(r'\b4k\b', t):
        return '2160'
    for r in ('1080', '720', '480', '360'):
        if r in t:
            return r
    return None


def _size_to_bytes(num, unit):
    units = {'TB': 1024 ** 4, 'GB': 1024 ** 3, 'MB': 1024 ** 2, 'KB': 1024}
    return float(num) * units.get(unit.upper(), 0) or None


def parse_size_label(text):
    """'1080p HEVC [2.2GB]' -> bytes"""
    m = re.search(r'(\d+(?:\.\d+)?)\s*(TB|GB|MB|KB)', text or '', re.I)
    return _size_to_bytes(m.group(1), m.group(2)) if m else None


def parse_hubcloud_size(html):
    """Read the 'File Size 1.34 GB' row on a hubcloud page -> bytes"""
    m = re.search(r'File Size[^0-9]{0,80}([\d.]+)\s*(TB|GB|MB|KB)', html or '', re.I)
    return _size_to_bytes(m.group(1), m.group(2)) if m else None


def filename_from_response(url, fallback="download.bin"):
    name = None
    m = re.search(r'filename%3D%22([^%]+)%22', url) or re.search(r'filename="?([^"&]+)"?', url)
    if m:
        name = unquote(m.group(1))
    if not name:
        path = urlparse(url).path.rstrip('/')
        name = os.path.basename(path) or fallback
    name = re.sub(r'[/\\]', '_', name)
    stem, ext = os.path.splitext(name)
    if len(name) > 120:            # opaque ids (googleusercontent) are enormous
        name = stem[:120 - len(ext)] + ext
    if not ext:
        name += ".bin"
    return name


def pick_best(links):
    """Prefer a direct Cloudflare R2 presigned link, then FSL, then others."""
    # direct file hosts first; pixel.hubcloud is only an interstitial that
    # expand_links() replaces with the real URL, so it ranks last.
    order = ("r2.cloudflarestorage.com", "r2.dev",
             "googleusercontent.com", "pixeldrain.dev/api", "drive.google.com",
             "workers.dev", "t3dl.php", "fuckingfast", "pixel.hubcloud")
    for needle in order:
        for l in links:
            if needle in l["url"]:
                return l
    return links[0] if links else None


# ------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="HDHub4u timer/redirect bypass")
    ap.add_argument("url", nargs="?", help="movie page URL (or server link with -b)")
    ap.add_argument("-q", "--quality", help="quality filter, e.g. 4K, 1080p, 720p")
    ap.add_argument("-l", "--list", action="store_true", help="list all qualities + direct links")
    ap.add_argument("-i", "--interactive", action="store_true", help="interactive picker")
    ap.add_argument("-b", "--bypass", action="store_true", help="resolve a single server link given as url")
    ap.add_argument("-d", "--download", action="store_true", help="download the resolved best link")
    ap.add_argument("-o", "--output", default="./downloads", help="output directory")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    dl = HDHub4u(output_dir=args.output, verbose=args.verbose)

    # --- single server link ---
    if args.bypass:
        if not args.url:
            ap.error("-b needs a URL")
        u = args.url
        if "hubdrive" in u:
            print("[*] hubdrive -> hubcloud -> final")
            hub = dl.hubdrive_to_hubcloud(u)
        elif "hubcloud" in u:
            hub = u
        elif "hubcdn" in u:
            hub = dl.hubcdn_to_hubcloud(u)
        else:
            print("[!] Unsupported link; pass a hubdrive/hubcloud/hubcdn URL")
            sys.exit(1)
        if not hub:
            print("[!] Could not unwind redirects")
            sys.exit(1)
        print(f"[*] hubcloud: {hub}")
        links = dl.resolve_final(hub)
        for l in links:
            print(f"  [{l['name']}] {l['url']}")
        if args.download and links:
            best = pick_best(links)
            print(f"[*] downloading best: [{best['name']}]")
            dl.download(best["url"])
        return

    if not args.url:
        ap.print_help()
        return

    # --- movie page ---
    print(f"\n=== HDHub4u bypass ===")
    print(f"[*] movie: {args.url}")
    title, options = dl.parse_movie_page(args.url)
    if not options:
        print("[!] No download options found on page")
        sys.exit(1)
    print(f"[*] title: {normalize_title(title)}")
    print(f"[*] {len(options)} download option(s)\n")

    cache = {}
    resolved = []
    for i, opt in enumerate(options, 1):
        marker = ""
        if args.quality:
            want = quality_res(args.quality)
            if want and quality_res(opt["label"]) != want:
                continue
            marker = " <--"
        print(f"[{i}] {opt['label']}  ({opt['server']}){marker}")
        method, links = dl.resolve_option(title, opt, cache)
        if method is None:
            print("    [!] could not resolve (server uses an obfuscated redirect)")
        else:
            via = method if not method.startswith("archive:") else "archive"
            if not links:
                print(f"    [!] resolved via {via} but no final links returned")
            for l in links:
                print(f"    - [{l['name']}] {l['url']}")
        resolved.append({"option": opt, "method": method, "links": links})
        print()

    if not args.download:
        return

    # choose what to download
    wanted = [r for r in resolved if r["links"]]
    if args.quality:
        want = quality_res(args.quality)
        if want:
            wanted = [r for r in wanted if quality_res(r["option"]["label"]) == want]
    if not wanted:
        print("[!] nothing downloadable matched")
        sys.exit(1)

    if args.interactive:
        choice = input("pick number to download (blank = best of all): ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(wanted):
            wanted = [wanted[int(choice) - 1]]
        elif choice:
            print("[!] invalid")
            sys.exit(1)

    for r in wanted:
        best = pick_best(r["links"])
        if not best:
            continue
        print(f"\n[*] {r['option']['label']} -> [{best['name']}]")
        if args.interactive and input("download this? [Y/n] ").strip().lower() == 'n':
            continue
        dl.download(best["url"])


if __name__ == "__main__":
    main()
