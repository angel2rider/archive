#!/usr/bin/env python3
"""
HDHub Agent — movie name / IMDb id -> direct download links
===========================================================
A machine-friendly layer on top of hdhub4u_bypass.py.

Given just a movie name ("jailer 2") or an IMDb id (tt15354918) it:
  1. resolves the IMDb id to a title (public suggestion API, no key needed)
  2. probes the rotating HDHub4u domains and finds the live one
  3. searches the site for the movie and picks the best match
  4. reuses hdhub4u_bypass to skip every timer and resolve final links
  5. falls back to the hblinks.lol archive when the site has no match

Interfaces (both speak JSON):
  CLI   python3 hdhub_agent.py search   "jailer 2"
        python3 hdhub_agent.py resolve  "jailer 2" -q 4K --json
        python3 hdhub_agent.py resolve  tt15354918 -q 1080p --json
        python3 hdhub_agent.py download "jailer 2" -q 4K
        python3 hdhub_agent.py serve    --port 8377

  HTTP  GET /health
        GET /search?q=<name or imdb id>
        GET /resolve?q=<name or imdb id>&quality=4K[&index=0]
        GET /download?q=...&quality=4K      (background task)
        GET /status[?task=<id>]
        GET /openapi.json                   (agent/plugin integration)
"""

import json
import os
import re
import sys
import time
import uuid
import shutil
import argparse
import subprocess
import threading
from difflib import SequenceMatcher
from urllib.parse import urlencode, urlparse, parse_qs
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# reuse everything the bypass already knows
from hdhub4u_bypass import (
    HDHub4u, normalize_title, quality_res, pick_best, clean_text,
    parse_size_label, filename_from_response, UA,
)

IMDB_SUGGEST = "https://v2.sg.media-imdb.com/suggestion/{c}/{q}.json"
SEARCH_API = "https://search.pingora.fyi/collections/post/documents/search"

# movies/domains.json is the domain registry; the site rotates constantly, so
# find_domain() checks the registry first and then probes guessed domains.
DOMAINS_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "domains.json")


def _registry_domain():
    """HDHub4u host from movies/domains.json ('' when missing/unreadable)."""
    try:
        with open(DOMAINS_JSON) as f:
            d = json.load(f).get("hdhub4u") or ""
        return urlparse(d).netloc or d.strip().rstrip("/")
    except Exception:
        return ""


def _candidates():
    out = []
    reg = _registry_domain()
    if reg:
        out.append(reg)
    for n in range(13, 32):
        for tld in ("cl", "com", "es", "in", "icu", "mx", "one", "fyi"):
            d = f"new{n}.hdhub4u.{tld}"
            if d not in out:
                out.append(d)
    for tld in ("cl", "es", "in", "icu", "mx", "com"):
        out.append(f"hdhub4u.{tld}")
    return out


# ------------------------------------------------------------------ agent
class HDHubAgent:
    def __init__(self, verbose=False):
        self.verbose = verbose
        self.domain = None

    def client(self, output_dir="./downloads"):
        return HDHub4u(output_dir=output_dir, verbose=self.verbose)

    def log(self, msg):
        if self.verbose:
            print(msg, file=sys.stderr)

    # ------------------------------------------------------------ imdb
    def imdb_to_title(self, imdb_id):
        """tt123456 -> {id, title, year, type} via IMDb's public suggestion API."""
        imdb_id = imdb_id.lower().strip()
        if not re.fullmatch(r'tt\d+', imdb_id):
            return None
        r = self.client().get(IMDB_SUGGEST.format(c=imdb_id[0], q=imdb_id))
        if not r or r.status_code != 200:
            return None
        try:
            for d in r.json().get("d", []):
                if d.get("id", "").lower() == imdb_id:
                    return {"id": imdb_id, "title": d.get("l", ""),
                            "year": d.get("y"), "type": d.get("qid", "")}
        except Exception:
            pass
        return None

    # ---------------------------------------------------------- domain
    def find_domain(self, timeout=5.0):
        if self.domain:
            return self.domain
        candidates = _candidates()

        def probe(domain):
            # the 3 KB sitemap index answers "is this domain live?" without
            # pulling the 361 KB homepage (same probe as hdtui)
            url = f"https://{domain}/sitemap.xml"
            try:
                import curl_cffi.requests as cr
                r = cr.get(url, impersonate="chrome120",
                           timeout=timeout, headers={"User-Agent": UA})
            except ImportError:
                try:
                    import requests as rq
                    r = rq.get(url, timeout=timeout,
                               headers={"User-Agent": UA})
                except Exception:
                    return None
            except Exception:
                return None
            if r.status_code == 200 and "hdhub4u" in r.text.lower():
                return domain
            return None

        # the registry entry is usually right: check it first (one request)
        # before fanning out over the guessed candidates
        reg = _registry_domain()
        if reg:
            d = probe(reg)
            if d:
                self.domain = d
                self.log(f"[*] live domain: {d} (registry)")
                return d

        with ThreadPoolExecutor(max_workers=24) as pool:
            rest = [d for d in candidates if d != reg]
            for fut in as_completed({pool.submit(probe, d): d for d in rest}):
                d = fut.result()
                if d:
                    self.domain = d
                    self.log(f"[*] live domain: {d}")
                    return d
        return None

    # ---------------------------------------------------------- search
    def search_site(self, query, limit=15):
        """Title search via the site's open Typesense proxy -> [{title, url}].

        The WordPress ?s= UI 302s guests to the homepage and /wp-json/ is
        disabled, so the JS search shell's proxy (search.pingora.fyi) is the
        only working path. Same proxy as scripts/site_hdhub4u.py.
        """
        domain = self.find_domain()
        if not domain:
            return [], None
        host = f"https://{domain}"
        params = {
            "q": query,
            "query_by": "post_title,category,stars,director,imdb_id",
            "query_by_weights": "4,2,2,2,4",
            "sort_by": "sort_by_date:desc",
            "limit": str(limit),
            "page": "1",
            "highlight_fields": "none",
            "use_cache": "true",
        }
        r = self.client().get(f"{SEARCH_API}?{urlencode(params)}",
                              referer=host + "/", origin=host)
        if not r or r.status_code != 200:
            return [], domain
        try:
            hits = r.json().get("hits", [])
        except Exception:
            return [], domain
        posts = {}
        for hit in hits:
            d = hit.get("document", {})
            permalink = d.get("permalink") or ""
            title = clean_text(d.get("post_title", ""))
            if not permalink or not title:
                continue
            url = permalink if permalink.startswith("http") else host + permalink
            posts[url] = title
        return [{"title": t, "url": u} for u, t in posts.items()], domain

    @staticmethod
    def score(query_title, candidate_title, year=None):
        q = normalize_title(query_title).lower()
        t = normalize_title(candidate_title).lower()
        if not q or not t:
            return 0.0
        qtok = set(re.findall(r"[a-z0-9]+", q))
        ttok = set(re.findall(r"[a-z0-9]+", t))
        if qtok and qtok <= ttok:
            base = 0.92                      # every query token is in the title
        else:
            ratio = SequenceMatcher(None, q, t).ratio()
            coverage = len(qtok & ttok) / len(qtok) if qtok else 0.0
            base = ratio * (1 + 0.35 * coverage)
        if year and re.search(rf"\b{year}\b", candidate_title):
            base = min(1.0, base + 0.05)
        # a visible year that disagrees with the query's year is a strong
        # signal we have the wrong title (Dark Knight vs Dark Tower etc.)
        qyear = year or re.search(r'\b(19|20)\d{2}\b', query_title or "")
        if isinstance(qyear, re.Match):
            qyear = qyear.group(0)
        cyear = re.search(r'\b(19|20)\d{2}\b', candidate_title)
        if qyear and cyear and str(qyear) != cyear.group(0):
            base -= 0.35
        return base

    def find_movie(self, query):
        """query (name / imdb id / movie URL) -> (candidates, imdb_info, domain).

        Returns candidates sorted by score, each {title, url, score}.
        """
        imdb = None
        query = (query or "").strip()
        if re.fullmatch(r'tt\d+', query, re.I):
            imdb = self.imdb_to_title(query)
            if not imdb:
                raise LookupError(f"IMDb id {query} not recognized")
            query_title = imdb["title"]
        else:
            query_title = query

        if query_title.startswith("http"):
            return [{"title": "", "url": query_title, "score": 1.0}], imdb, self.domain

        posts, domain = self.search_site(query_title)
        scored = sorted(
            (dict(p, score=round(self.score(query_title, p["title"]),
                                3)) for p in posts),
            key=lambda x: x["score"], reverse=True)
        return scored, imdb, domain

    # ---------------------------------------------------------- resolve
    def resolve_server_link(self, server_url, output_dir="./downloads"):
        """Resolve one hubdrive / hubcloud / hubcdn link directly."""
        c = self.client(output_dir)
        u = server_url
        host = urlparse(u).netloc
        if "hubdrive" in u:
            hub = c.hubdrive_to_hubcloud(u)
        elif "hubcdn" in u:
            hub = c.hubcdn_to_hubcloud(u)
        elif "hubcloud" in u:
            hub = u
        else:
            return {"error": "unsupported server link (need hubdrive/hubcloud/hubcdn)",
                    "url": u}
        if not hub:
            return {"error": "could not unwind redirects", "url": u}
        links = c.resolve_final(hub)
        entry = {"label": "single server link", "server": host,
                 "resolved_via": "direct", "links": links}
        if links:
            entry["best"] = pick_best(links)
        return {"title": None, "url": u, "qualities": [entry]}

    def resolve_page(self, movie_url, quality=None, output_dir="./downloads"):
        """Parse a movie page and resolve every (or one) quality. -> dict"""
        c = self.client(output_dir)
        title, options = c.parse_movie_page(movie_url)
        if not options:
            return {"error": "no download options found on page", "url": movie_url}
        raw_title = title            # keep the year for archive matching
        if title:
            title = normalize_title(title)
        if quality:
            want = quality_res(quality)
            options = [o for o in options
                       if not want or quality_res(o["label"]) == want]
            if not options:
                return {"error": f"no option matching quality {quality}",
                        "url": movie_url}

        cache = {}

        def work(opt):
            method, links = c.resolve_option(raw_title, opt, cache)
            return opt, method, links

        results = []
        with ThreadPoolExecutor(max_workers=12) as pool:
            futures = [pool.submit(work, o) for o in options]
            for fut in as_completed(futures):
                opt, method, links = fut.result()
                entry = {
                    "label": opt["label"],
                    "server": opt["server"],
                    "resolved_via": (method or "failed"),
                    "size_bytes": parse_size_label(opt["label"]),
                    "links": links,
                }
                if links:
                    entry["best"] = pick_best(links)
                results.append(entry)

        results.sort(key=lambda e: _res_order(e["label"]))
        return {"title": title, "url": movie_url, "qualities": results}

    def resolve_archive(self, title, quality=None, output_dir="./downloads"):
        """No movie page needed: resolve straight from the hblinks archive.

        WordPress search is AND-based, so a long title can miss; retry with
        progressively shorter queries and keep only relevant hits.
        """
        c = self.client(output_dir)
        norm = normalize_title(title)
        toks = re.findall(r"[a-z0-9]+", norm.lower())
        queries = [norm]
        if len(toks) > 3:
            queries.append(" ".join(toks[:3]))
        if len(toks) > 2:
            queries.append(" ".join(toks[:2]))

        candidates, seen = [], set()
        for q in queries:
            for cand in c.search_hblinks(q):
                if cand["url"] in seen:
                    continue
                if self.score(title, cand["title"]) < 0.7:
                    continue
                seen.add(cand["url"])
                candidates.append(cand)
        candidates.sort(key=lambda x: self.score(title, x["title"]), reverse=True)
        out = []
        for cand in candidates[:8]:
            if quality:
                want = quality_res(quality)
                got = quality_res(cand["title"])
                if want and got and got != want:
                    continue
            hub = c.archive_to_hubcloud(cand["url"])
            if not hub:
                continue
            links = c.resolve_final(hub)
            if not links:
                continue
            entry = {
                "label": cand["title"],
                "server": "hblinks archive",
                "resolved_via": "archive:" + cand["title"][:60],
                "size_bytes": parse_size_label(cand["title"]),
                "links": links,
                "best": pick_best(links),
            }
            out.append(entry)
        out.sort(key=lambda e: _res_order(e["label"]))
        return {"title": norm, "url": None, "via": "hblinks archive",
                "qualities": out}

    # -------------------------------------------------------- download
    def mirror_urls(self, links, best_url, limit=3):
        """Other links serving the same file (identical Content-Disposition
        filename) -> aria2c can split across their hosts, 16 conns each."""
        target = filename_from_response(best_url)
        out = []
        for l in links or []:
            u = l["url"] if isinstance(l, dict) else l
            if u != best_url and filename_from_response(u) == target:
                out.append(u)
                if len(out) >= limit - 1:
                    break
        return out

    def download(self, url, referer=None, output_dir="./downloads",
                 filename=None, task=None, extra_urls=None):
        """Blocking download (aria2c 16 connections, else curl)."""
        os.makedirs(output_dir, exist_ok=True)
        filename = filename or filename_from_response(url)
        logpath = os.path.join(output_dir, ".dl-task-%s.log" % (task or "cli"))

        if shutil.which("aria2c"):
            cmd = ["aria2c", "-x", "16", "--max-connection-per-server", "16",
                   "--split", "32", "--min-split-size", "1M",
                   "-k", "1M", "--continue=true", "--auto-file-renaming=false",
                   "--file-allocation=none", "--max-tries=5",
                   "--connect-timeout", "10", "--timeout", "30",
                   "-d", output_dir, "-o", filename,
                   "--referer=" + (referer or url)]
            cmd.append(url)
            for u in (extra_urls or []):
                if u != url:
                    cmd.append(u)
        else:
            cmd = ["curl", "-L", "-C", "-", "--retry", "5", "--retry-delay", "3",
                   "-o", os.path.join(output_dir, filename), url]
            if referer:
                cmd[1:1] = ["-e", referer]

        with open(logpath, "w") as log:
            log.write(" ".join(cmd) + "\n\n")
            log.flush()
            rc = subprocess.call(cmd, stdout=log, stderr=log)
        return {"ok": rc == 0, "file": os.path.join(output_dir, filename),
                "log": logpath}


def _res_order(label):
    r = quality_res(label)
    try:
        return -int(r)
    except (TypeError, ValueError):
        return 0


# ------------------------------------------------------------- JSON shape
def resolve_json(agent, query, quality=None, index=None, output_dir="./downloads"):
    MIN_MATCH_SCORE = 0.55   # weaker site matches are treated as no match
    out = {"query": query, "quality": quality, "resolved_at": int(time.time())}
    try:
        candidates, imdb, domain = agent.find_movie(query)
    except LookupError as e:
        return {"error": str(e)}
    if domain:
        out["domain"] = domain
    if imdb:
        out["imdb"] = imdb
    out["matches"] = candidates[:10]

    # an explicit --index overrides scoring; otherwise only confident
    # matches are used and everything else goes to the archive fallback
    if index is None and candidates and candidates[0]["score"] < MIN_MATCH_SCORE:
        candidates = []

    if not candidates:
        # no site match -> archive-only path, keyed on the raw query
        title = (imdb or {}).get("title") or query
        res = agent.resolve_archive(title, quality, output_dir)
        res.update({"query": query, "imdb": imdb,
                    "fallback": "hblinks archive", "matches": []})
        return res

    pick = candidates[0]
    if index is not None:
        try:
            pick = candidates[int(index)]
        except IndexError:
            return {"error": f"index out of range (0-{len(candidates)-1})"}
    res = (agent.resolve_server_link(pick["url"], output_dir)
           if any(s in pick["url"] for s in ("hubdrive.", "hubcloud.", "hubcdn."))
           and "hdhub4u" not in pick["url"]
           else agent.resolve_page(pick["url"], quality, output_dir))
    res.update({"query": query, "imdb": imdb, "match": pick})
    if not any(q.get("links") for q in res.get("qualities", []) if isinstance(q, dict)):
        # page resolved but produced no usable links -> try the archive
        archive = agent.resolve_archive(
            res.get("title") or pick["title"], quality, output_dir)
        if archive.get("qualities"):
            archive.update({"query": query, "imdb": imdb,
                            "match": pick, "fallback": "hblinks archive"})
            return archive
    return res


# ------------------------------------------------------------ HTTP server
class TaskRegistry:
    def __init__(self):
        self.lock = threading.Lock()
        self.tasks = {}

    def start(self, agent, url, referer, output_dir, filename, label,
              extra_urls=None):
        task_id = uuid.uuid4().hex[:8]
        rec = {"id": task_id, "status": "downloading", "url": url,
               "label": label, "output_dir": output_dir,
               "file": os.path.join(output_dir, filename), "started": int(time.time())}
        with self.lock:
            self.tasks[task_id] = rec

        def run():
            result = agent.download(url, referer=referer, output_dir=output_dir,
                                    filename=filename, task=task_id,
                                    extra_urls=extra_urls)
            with self.lock:
                rec["status"] = "done" if result["ok"] else "failed"
                rec["finished"] = int(time.time())

        threading.Thread(target=run, daemon=True).start()
        return rec


def make_handler(agent, default_output):
    registry = TaskRegistry()
    tasks = registry  # exposed for /status

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, payload):
            body = json.dumps(payload, indent=2, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}

            if path == "/health":
                live = agent.find_domain()
                self._send(200, {"ok": True, "domain": live,
                                 "tasks": len(tasks.tasks)})
                return

            if path == "/openapi.json":
                self._send(200, OPENAPI)
                return

            if path == "/status":
                with tasks.lock:
                    if qs.get("task"):
                        t = tasks.tasks.get(qs["task"])
                        self._send(200, t or {"error": "unknown task"})
                    else:
                        self._send(200, {"tasks": list(tasks.tasks.values())})
                return

            if path == "/search":
                q = qs.get("q", "").strip()
                if not q:
                    self._send(400, {"error": "missing ?q="})
                    return
                try:
                    candidates, imdb, domain = agent.find_movie(q)
                except LookupError as e:
                    self._send(404, {"error": str(e)})
                    return
                self._send(200, {"query": q, "imdb": imdb, "domain": domain,
                                 "matches": candidates[:10]})
                return

            if path == "/resolve":
                q = qs.get("q", "").strip()
                if not q:
                    self._send(400, {"error": "missing ?q="})
                    return
                result = resolve_json(agent, q, qs.get("quality"),
                                      qs.get("index"),
                                      qs.get("output", default_output))
                code = 200 if not result.get("error") else 404
                self._send(code, result)
                return

            if path == "/download":
                q = qs.get("q", "").strip()
                if not q:
                    self._send(400, {"error": "missing ?q="})
                    return
                result = resolve_json(agent, q, qs.get("quality"),
                                      qs.get("index"),
                                      qs.get("output", default_output))
                quals = [x for x in result.get("qualities", []) if x.get("best")]
                if not quals:
                    self._send(404, result)
                    return
                chosen = quals[0]
                if qs.get("label"):
                    want = qs["label"].lower()
                    for x in quals:
                        if want in x["label"].lower():
                            chosen = x
                            break
                best = chosen["best"]
                mirrors = agent.mirror_urls(chosen.get("links") or [],
                                            best["url"])
                rec = registry.start(
                    agent, best["url"], result.get("url") or chosen.get("label"),
                    qs.get("output", default_output),
                    filename_from_response(best["url"]),
                    chosen["label"], extra_urls=mirrors)
                self._send(202, {"task": rec, "resolved": result})
                return

            self._send(404, {"error": "unknown endpoint",
                             "endpoints": ["/health", "/search?q=", "/resolve?q=",
                                           "/download?q=", "/status", "/openapi.json"]})

    return Handler


OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "HDHub Agent",
             "version": "1.0",
             "description": ("Resolve direct download links for movies by name "
                             "or IMDb id, bypassing timer/redirect pages. "
                             "Links expire in 5-8 hours; re-resolve on 403.")},
    "servers": [{"url": "/"}],
    "paths": {
        "/health": {"get": {"summary": "Liveness + live domain",
                            "responses": {"200": {"description": "ok"}}}},
        "/search": {"get": {"summary": "Find movie pages by name or IMDb id",
                            "parameters": [{"name": "q", "in": "query", "required": True,
                                            "schema": {"type": "string"}}],
                            "responses": {"200": {"description": "matches"}}}},
        "/resolve": {"get": {"summary": "Resolve final direct links for a title",
                             "parameters": [
                                 {"name": "q", "in": "query", "required": True,
                                  "schema": {"type": "string"}},
                                 {"name": "quality", "in": "query",
                                  "schema": {"type": "string",
                                             "enum": ["4K", "1080p", "720p", "480p"]}},
                                 {"name": "index", "in": "query",
                                  "schema": {"type": "integer"}}],
                             "responses": {"200": {"description": "qualities + links"},
                                           "404": {"description": "not found"}}}},
        "/download": {"get": {"summary": "Resolve and start a background download",
                              "parameters": [{"name": "q", "in": "query", "required": True,
                                              "schema": {"type": "string"}}],
                              "responses": {"202": {"description": "task started"}}}},
        "/status": {"get": {"summary": "Download task status",
                            "parameters": [{"name": "task", "in": "query",
                                            "schema": {"type": "string"}}],
                            "responses": {"200": {"description": "tasks"}}}},
    },
}


# -------------------------------------------------------------------- cli
def _print_search(result):
    if result.get("imdb"):
        i = result["imdb"]
        print(f"[*] IMDb: {i['title']} ({i.get('year') or '?'}), {i['id']}")
    if result.get("domain"):
        print(f"[*] site: {result['domain']}")
    for n, m in enumerate(result.get("matches", [])):
        print(f"  [{n}] {m['score']:.2f}  {m['title']}\n        {m['url']}")


def _print_resolve(result):
    if result.get("error"):
        print(f"[!] {result['error']}")
        return
    print(f"[*] {result.get('title') or result.get('query')}"
          + (f"  (via {result['fallback']})" if result.get("fallback") else ""))
    for x in result.get("qualities", []):
        print(f"\n  [{x['label']}]  ({x['server']}, via {x['resolved_via']})")
        if not x.get("links"):
            print("    [!] no links")
        for l in x["links"]:
            mark = " <-- best" if x.get("best", {}).get("url") == l["url"] else ""
            print(f"    - [{l['name']}] {l['url']}{mark}")


def main():
    ap = argparse.ArgumentParser(
        description="HDHub Agent: movie name / IMDb id -> direct links")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("search", help="find the movie page for a name/imdb id")
    p.add_argument("query")
    p.add_argument("--json", action="store_true", dest="as_json")

    p = sub.add_parser("resolve", help="resolve direct links (json by default)")
    p.add_argument("query")
    p.add_argument("-q", "--quality", help="4K, 1080p, 720p, 480p")
    p.add_argument("--index", type=int, help="pick the n-th search match")
    p.add_argument("-o", "--output", default="./downloads")

    p = sub.add_parser("download", help="resolve + download the best link")
    p.add_argument("query")
    p.add_argument("-q", "--quality")
    p.add_argument("--index", type=int)
    p.add_argument("-o", "--output", default="./downloads")

    p = sub.add_parser("serve", help="run the JSON HTTP API")
    p.add_argument("--port", type=int, default=8377)
    p.add_argument("-o", "--output", default="./downloads")
    p.add_argument("-v", "--verbose", action="store_true")

    args = ap.parse_args()

    agent = HDHubAgent(verbose=getattr(args, "verbose", False))

    if args.cmd == "search":
        try:
            candidates, imdb, domain = agent.find_movie(args.query)
        except LookupError as e:
            print(f"[!] {e}")
            sys.exit(1)
        result = {"query": args.query, "imdb": imdb, "domain": domain,
                  "matches": candidates[:10]}
        if args.as_json:
            print(json.dumps(result, indent=2))
        else:
            _print_search(result)
        return

    if args.cmd == "resolve":
        result = resolve_json(agent, args.query, args.quality, args.index,
                              args.output)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return

    if args.cmd == "download":
        result = resolve_json(agent, args.query, args.quality, args.index,
                              args.output)
        quals = [x for x in result.get("qualities", []) if x.get("best")]
        if not quals:
            print(json.dumps(result, indent=2))
            sys.exit(1)
        chosen = quals[0]
        best = chosen["best"]
        print(f"[*] {result.get('title')}: {chosen['label']}")
        print(f"[*] best link: [{best['name']}]")
        out = agent.download(best["url"],
                             referer=result.get("url") or chosen.get("label"),
                             output_dir=args.output,
                             extra_urls=agent.mirror_urls(chosen.get("links") or [],
                                                          best["url"]))
        print("done" if out["ok"] else "FAILED", out["file"])
        sys.exit(0 if out["ok"] else 1)

    if args.cmd == "serve":
        handler = make_handler(agent, args.output)
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
        print(f"HDHub Agent API on http://127.0.0.1:{args.port}"
              f"  (openapi: /openapi.json)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
