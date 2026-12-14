#!/usr/bin/env python3
"""
Index Agent — a.111477.xyz "Index of /" -> working download links
=================================================================
The listing pages of the site are plain HTML and open, but no file byte is
served from the index host. Every file answers with a redirect:

    https://a.111477.xyz/movies/<Title>/<file>.mkv                 -> 307
    https://p.111477.xyz/bulk?u=<url-encoded direct url>           -> Cloudflare check

The second URL is what the site's own "Download via proxy" button opens, and it
is the only URL that actually delivers bytes — once a browser has passed the
Cloudflare check on p.111477.xyz (a session cookie, cf_clearance). That cookie
is bound to the client's user agent and IP, so it is used for the download too.

The tool therefore:
  1. lists every file of a page: name, size, quality, direct URL, gate URL
  2. builds the gate URL byte-for-byte like the server's own redirect
  3. verifies a gate URL with a 1-byte range request before a download starts
  4. downloads through the gate with aria2c (16 connections) or curl
  5. backs off on the zone's rate limit (429 / "error code 1015", Retry-After)
  6. searches a whole section (movies, tvs, kdrama, asiandrama) in one request

Usage:
  python3 index_agent.py list     "<page url>"
  python3 index_agent.py search   "thunderbolts" --section movies
  python3 index_agent.py link     "<page url>" --pick 5            # gate URLs
  python3 index_agent.py verify   "<gate url>" --cookie-file cf-cookies.txt
  python3 index_agent.py download "<page url>" --pick 5 --cookie-file cf-cookies.txt

What to do once: open https://p.111477.xyz/bulk?u=<any file> in Chrome, pass the
"verify you are human" check, then export the cookies of 111477.xyz (extension
"Get cookies.txt LOCALLY" -> Export) to cf-cookies.txt. Without that cookie the
gate answers 403 "Just a moment...", which no script can pass.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from difflib import SequenceMatcher
from urllib.parse import quote_plus, unquote, urljoin

try:
    import curl_cffi.requests as requests
    CURL_CFFI = True
except ImportError:
    import requests
    CURL_CFFI = False

BASE = "https://a.111477.xyz"
GATE = "https://p.111477.xyz/bulk?u="
GATE_HOST = "p.111477.xyz"
SECTIONS = ("movies", "tvs", "kdrama", "asiandrama", "misc")
CACHE_DIR = os.path.join(os.path.expanduser("~"),
                         "Library", "Caches", "index-agent")
CACHE_TTL = 6 * 3600

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
IMPERSONATE = ("chrome131", "chrome124", "chrome120", "chrome")

ROW_RE = re.compile(
    r'<tr data-entry="true" data-name="(?P<name>[^"]*)" data-url="(?P<path>[^"]*)">'
    r'(?P<rest>.*?)</tr>', re.S)
SIZE_RE = re.compile(r'data-sort="(-?\d+)"')

QUALITY = (("1080p", "1080p"), ("720p", "720p"),
           ("480p", "480p"), ("360p", "360p"))
TAGS = (("remux", "REMUX"), ("bluray", "BluRay"), ("blu-ray", "BluRay"),
        ("webrip", "WEBRip"), ("web-dl", "WEB-DL"), ("webdl", "WEB-DL"),
        ("hdr", "HDR"), ("dolby vision", "DV"), ("av1", "AV1"),
        ("x265", "x265"), ("h265", "x265"), ("hevc", "HEVC"),
        ("x264", "x264"), ("atmos", "Atmos"), ("truehd", "TrueHD"),
        ("ddp", "DDP"), ("multi", "MULTi"))


class Challenge(Exception):
    """p.111477.xyz wants the Cloudflare check passed by a human."""


class RateLimited(Exception):
    """The zone kept answering 429 / error code 1015."""


# ---------------------------------------------------------------- url helpers
def gate_url(direct_url):
    """The URL the site's own download button opens for a file.

    The server decodes the target and re-encodes it, so `%20` becomes `+`;
    unquoting first reproduces that exactly.
    """
    return GATE + quote_plus(unquote(direct_url))


def page_url(target):
    """Normalise a page URL: accept a bare /movies/<Title>/ path."""
    if target.startswith("http"):
        return target
    if target.startswith("/"):
        return BASE + target
    return f"{BASE}/movies/{target}/"


def filename_of(direct_url):
    return unquote(direct_url.rstrip("/").rsplit("/", 1)[-1])


def human_size(n):
    if n is None or n < 0:
        return "-"
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024
    return f"{value:.2f} TB"


def quality_of(name):
    low = name.lower()
    if "2160p" in low:
        return "4K"
    tokens = set(re.split(r"[^a-z0-9]+", low))
    if "4k" in tokens or "uhd" in tokens:
        return "4K"
    for token, label in QUALITY:
        if token in low:
            return label
    return ""


def tags_of(name):
    low = name.lower()
    return [label for token, label in TAGS if token in low]


def clean_name(name):
    name = name.replace("&amp;", "&").replace("&#038;", "&")
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def similar(query, name):
    q, n = clean_name(query), clean_name(name)
    if not q or not n:
        return 0.0
    score = SequenceMatcher(None, q, n).ratio()
    if q in n:
        score += 0.35 * len(q) / max(len(n), 1) + 0.2
    return round(min(score, 1.0), 3)


def parse_entries(html, origin):
    """Rows of a listing page -> [dict]."""
    entries = []
    for m in ROW_RE.finditer(html):
        path = m.group("path")
        is_dir = path.endswith("/")
        direct = urljoin(origin + "/", path.lstrip("/"))
        size = -1
        sm = SIZE_RE.search(m.group("rest"))
        if sm:
            size = int(sm.group(1))
        if is_dir:
            name = unquote(path.rstrip("/").rsplit("/", 1)[-1])
        else:
            name = m.group("name")
        entries.append({
            "name": name,
            "path": path,
            "size_bytes": size,
            "size": human_size(size),
            "dir": is_dir,
            "quality": quality_of(name),
            "tags": tags_of(name),
            "direct_url": direct,
            "gate_url": None if is_dir else gate_url(direct),
        })
    return entries


# -------------------------------------------------------------- cookie files
def load_cookies(cookie_file):
    """Netscape cookies.txt -> 'name=value; ...' for the site's domains."""
    if not cookie_file or not os.path.exists(cookie_file):
        return ""
    pairs = []
    with open(cookie_file, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("#") or "\t" not in line:
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 7:
                continue
            domain, _flag, _path, _secure, _expiry, key, value = parts[:7]
            if "111477.xyz" in domain:
                pairs.append(f"{key}={value}")
    return "; ".join(pairs)


# -------------------------------------------------------------------- client
class Index:
    def __init__(self, cookie=None, cookie_file=None, ua=UA, delay=5.0,
                 retries=6, verbose=False, refresh=False):
        self.ua = ua
        self.cookie = "; ".join(p for p in (load_cookies(cookie_file),
                                            cookie or "") if p)
        self.delay = delay
        self.retries = retries
        self.verbose = verbose
        self.refresh = refresh
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })
        if self.cookie:
            self.session.headers["Cookie"] = self.cookie
        self._last = 0.0

    # -- transport
    def _pace(self):
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()

    def _send(self, url, headers=None, allow_redirects=True):
        kw = dict(headers=headers or self.session.headers, timeout=90,
                  allow_redirects=allow_redirects)
        if CURL_CFFI:
            for value in IMPERSONATE:
                try:
                    return self.session.get(url, impersonate=value, **kw)
                except TypeError:
                    continue
                except ValueError:
                    continue
        return self.session.get(url, **kw)

    def fetch(self, url, allow_redirects=True):
        """GET with rate-limit backoff; raises Challenge on the CF page."""
        error = None
        for attempt in range(self.retries):
            self._pace()
            try:
                r = self._send(url, allow_redirects=allow_redirects)
            except Exception as exc:                      # noqa: BLE001
                error = exc
                if self.verbose:
                    print(f"[!] GET {url[:80]} failed: {exc}")
                time.sleep(3)
                continue
            body = r.text[:4000]
            if r.status_code == 429 or "error code: 1015" in body:
                wait = int(r.headers.get("retry-after") or 15)
                if self.verbose:
                    print(f"[*] rate limited, waiting {wait}s")
                time.sleep(wait)
                continue
            if r.headers.get("cf-mitigated") == "challenge" or "Just a moment" in body:
                raise Challenge(url)
            if self.verbose:
                print(f"[*] GET {url[:80]} -> {r.status_code}")
            return r
        raise RateLimited(f"{url[:80]}: {error or 'still rate limited'}")

    # -- pages
    def entries(self, target):
        url = page_url(target)
        r = self.fetch(url)
        if r.status_code != 200:
            raise RateLimited(f"{url}: HTTP {r.status_code}")
        origin = "/".join(url.split("/")[:3])
        return parse_entries(r.text, origin)

    def section(self, section):
        """A whole section listing, cached for CACHE_TTL."""
        os.makedirs(CACHE_DIR, exist_ok=True)
        cache = os.path.join(CACHE_DIR, section + ".html")
        if not self.refresh and os.path.exists(cache):
            if time.time() - os.path.getmtime(cache) < CACHE_TTL:
                with open(cache, encoding="utf-8") as fh:
                    return fh.read()
        url = f"{BASE}/{section}/"
        r = self.fetch(url)
        if r.status_code != 200:
            raise RateLimited(f"{url}: HTTP {r.status_code}")
        with open(cache, "w", encoding="utf-8") as fh:
            fh.write(r.text)
        return r.text

    # -- the gate itself
    def verify(self, url):
        """1-byte ranged GET through the gate: is the cookie good?"""
        target = url if GATE_HOST in url else gate_url(url)
        headers = dict(self.session.headers)
        headers["Range"] = "bytes=0-0"
        self._pace()
        try:
            r = self._send(target, headers=headers)
        except Exception as exc:                          # noqa: BLE001
            return {"ok": False, "status": 0, "reason": str(exc), "url": target}
        ctype = r.headers.get("content-type", "")
        total = None
        crange = r.headers.get("content-range", "")
        if "/" in crange:
            try:
                total = int(crange.rsplit("/", 1)[1])
            except ValueError:
                total = None
        if r.headers.get("cf-mitigated") == "challenge" or "Just a moment" in r.text[:4000]:
            return {"ok": False, "status": r.status_code, "url": target,
                    "reason": "cloudflare check (pass it once in a browser, "
                              "then export cf_clearance)"}
        if r.status_code in (200, 206) and "text/html" not in ctype:
            return {"ok": True, "status": r.status_code, "url": target,
                    "content_type": ctype,
                    "size_bytes": total or int(r.headers.get("content-length") or 0)}
        return {"ok": False, "status": r.status_code, "url": target,
                "content_type": ctype, "reason": "not a file response"}

    # -- download
    def download(self, entry, output_dir):
        if entry["dir"]:
            return {"ok": False, "file": None, "reason": "entry is a directory"}
        os.makedirs(output_dir, exist_ok=True)
        filename = filename_of(entry["direct_url"])
        dest = os.path.join(output_dir, filename)
        gate = entry.get("gate_url") or gate_url(entry["direct_url"])

        if shutil.which("aria2c"):
            cmd = ["aria2c", "-x", "16", "-s", "16", "-k", "1M",
                   "--continue=true", "--auto-file-renaming=false",
                   "--file-allocation=none", "--max-tries=5",
                   "--retry-wait=5", "--connect-timeout=15", "--timeout=60",
                   "--user-agent=" + self.ua,
                   "--referer=" + entry["direct_url"],
                   "-d", os.path.abspath(output_dir), "-o", filename, gate]
            if self.cookie:
                cmd.insert(-1, "--header=Cookie: " + self.cookie)
            if self.verbose:
                print("[*] " + " ".join(cmd))
            rc = subprocess.call(cmd)
            return {"ok": rc == 0, "file": dest, "command": cmd}

        cmd = ["curl", "-L", "-C", "-", "--retry", "5", "--retry-delay", "5",
               "-A", self.ua, "-e", entry["direct_url"], "-o", dest]
        if self.cookie:
            cmd += ["-H", "Cookie: " + self.cookie]
        cmd.append(gate)
        if self.verbose:
            print("[*] " + " ".join(cmd))
        rc = subprocess.call(cmd)
        return {"ok": rc == 0, "file": dest, "command": cmd}


# ------------------------------------------------------------------- outputs
def print_entries(entries, only_files=True, quality=None):
    shown = [e for e in entries if (not only_files or not e["dir"])
             and (not quality or e["quality"].lower() == quality.lower())]
    if not shown:
        print("nothing on that page")
        return
    width = max(len(e["size"]) for e in shown)
    for i, e in enumerate(shown, 1):
        label = e["quality"] or ("dir" if e["dir"] else "file")
        print(f"{i:2d}. [{label:5s}] {e['size']:>{width}s}  {e['name']}")
        print(f"           {e['gate_url'] or e['direct_url']}")


def challenge_help():
    return (
        "\nThe gate p.111477.xyz is behind a Cloudflare check.\n"
        "Pass it once in the browser, then the cookie:\n"
        "  1. open  https://p.111477.xyz/bulk?u=<any file url>  in Chrome\n"
        "  2. tick \"Verify you are human\"\n"
        "  3. export the cookies of 111477.xyz (Get cookies.txt LOCALLY) to cf-cookies.txt\n"
        "  4. re-run with  --cookie-file cf-cookies.txt  (or --cookie 'cf_clearance=...')\n"
    )


def build_client(args):
    return Index(cookie=getattr(args, "cookie", None),
                 cookie_file=getattr(args, "cookie_file", None),
                 ua=args.ua, delay=args.delay, retries=args.retries,
                 verbose=args.verbose, refresh=getattr(args, "refresh", False))


def add_common(p):
    p.add_argument("--cookie", help="cookie header, e.g. 'cf_clearance=...'")
    p.add_argument("--cookie-file", help="Netscape cookies.txt exported from the browser")
    p.add_argument("--ua", default=UA, help="user agent (must match the one that passed the check)")
    p.add_argument("--delay", type=float, default=5.0, help="seconds between requests (default 5)")
    p.add_argument("--retries", type=int, default=6, help="attempts per request (default 6)")
    p.add_argument("--json", action="store_true", dest="as_json")
    p.add_argument("-v", "--verbose", action="store_true")


def main():
    ap = argparse.ArgumentParser(description="a.111477.xyz index -> working download URLs")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="every file of a page: size, quality, URLs")
    p.add_argument("url", help="page URL, /movies/<Title>/ path, or title")
    p.add_argument("-q", "--quality", help="only this quality: 4K, 1080p, 720p, 480p")
    add_common(p)

    p = sub.add_parser("search", help="find a title across a whole section")
    p.add_argument("query")
    p.add_argument("--section", default="movies", help="movies (default), tvs, kdrama, asiandrama, misc")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--refresh", action="store_true", help="ignore the 6 h section cache")
    add_common(p)

    p = sub.add_parser("link", help="gate URLs for a page (or one file)")
    p.add_argument("url")
    p.add_argument("--pick", type=int, help="only the Nth file of the page")
    p.add_argument("--open", action="store_true", help="open the URL(s) in the browser")
    add_common(p)

    p = sub.add_parser("verify", help="check a gate URL with a 1-byte range request")
    p.add_argument("url", help="gate URL or direct file URL")
    add_common(p)

    p = sub.add_parser("download", help="download through the gate")
    p.add_argument("url", help="page URL or direct file URL")
    p.add_argument("--pick", type=int, default=1, help="which file of the page (default 1)")
    p.add_argument("-o", "--output", default="./downloads")
    p.add_argument("-q", "--quality", help="only this quality: 4K, 1080p, 720p, 480p")
    add_common(p)

    args = ap.parse_args()
    client = build_client(args)

    try:
        if args.cmd == "list":
            entries = client.entries(args.url)
            files = [e for e in entries if not e["dir"]]
            if args.quality:
                files = [e for e in files if e["quality"].lower() == args.quality.lower()]
            if args.as_json:
                print(json.dumps({"ok": True, "page": page_url(args.url),
                                  "files": files}, indent=2, ensure_ascii=False))
            else:
                print(f"{page_url(args.url)}\n")
                print_entries(entries, quality=args.quality)
            return 0

        if args.cmd == "search":
            html = client.section(args.section)
            entries = parse_entries(html, f"{BASE}/{args.section}")
            scored = []
            for e in entries:
                score = similar(args.query, e["name"])
                if score >= 0.45:
                    scored.append((score, e))
            scored.sort(key=lambda x: -x[0])
            scored = scored[:args.limit]
            if args.as_json:
                print(json.dumps({"ok": True, "query": args.query,
                                  "section": args.section,
                                  "matches": [{"score": s, **e} for s, e in scored]},
                                 indent=2, ensure_ascii=False))
            elif not scored:
                print(f"no match for {args.query!r} in {args.section}")
            else:
                for score, e in scored:
                    print(f"{score:5.2f}  {e['size']:>9s}  {e['name']}")
                    print(f"       {e['direct_url']}")
            return 0

        if args.cmd == "link":
            if args.url.startswith("http") and not args.url.rstrip("/").endswith("/") \
                    and "a.111477.xyz" in args.url and "." in args.url.rsplit("/", 1)[-1]:
                targets = [{"name": filename_of(args.url), "gate_url": gate_url(args.url),
                            "direct_url": args.url, "dir": False, "size": "-",
                            "quality": quality_of(args.url)}]
            else:
                entries = client.entries(args.url)
                targets = [e for e in entries if not e["dir"]]
            if args.pick:
                if args.pick > len(targets):
                    print(f"page has {len(targets)} files")
                    return 1
                targets = [targets[args.pick - 1]]
            for e in targets:
                print(e["gate_url"])
            if args.open:
                for e in targets:
                    subprocess.call(["open", e["gate_url"]])
            return 0

        if args.cmd == "verify":
            result = client.verify(args.url)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            if not result["ok"]:
                print(challenge_help())
                return 1
            return 0

        if args.cmd == "download":
            if GATE_HOST in args.url or ("a.111477.xyz" in args.url
                                         and "." in args.url.rsplit("/", 1)[-1]):
                entries = client.entries(args.url.rsplit("/", 1)[0] + "/") \
                    if GATE_HOST not in args.url else []
                direct = args.url
                entry = next((e for e in entries
                              if e["direct_url"] == direct), None)
                if entry is None:
                    name = filename_of(direct)
                    entry = {"name": name, "dir": False, "size": "-",
                             "quality": quality_of(name),
                             "direct_url": direct, "gate_url": gate_url(direct)}
            else:
                entries = [e for e in client.entries(args.url) if not e["dir"]]
                if args.quality:
                    entries = [e for e in entries
                               if e["quality"].lower() == args.quality.lower()]
                if not entries:
                    print("nothing to download")
                    return 1
                if args.pick > len(entries):
                    print(f"page has {len(entries)} files")
                    return 1
                entry = entries[args.pick - 1]

            check = client.verify(entry["gate_url"])
            if not check["ok"]:
                print(f"[!] gate not cleared: {check.get('reason')}")
                print(challenge_help())
                return 1
            print(f"[*] {entry['size']}  {entry['name']}")
            result = client.download(entry, args.output)
            print(("done " if result["ok"] else "FAILED ") + str(result["file"]))
            return 0 if result["ok"] else 1

    except Challenge:
        print(f"[!] Cloudflare check in the way for {args.url}")
        print(challenge_help())
        return 1
    except RateLimited as exc:
        print(f"[!] rate limited: {exc}")
        print("    the zone answers 429 / error 1015 for a few requests a minute;")
        print("    raise --delay (default 5 s) or wait a minute and re-run.")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
