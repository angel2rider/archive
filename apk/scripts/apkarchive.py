#!/usr/bin/env python3
"""apkarchive.py - slow, resumable APK archiver built for GitHub Actions.

Binaries never live on a workstation. Every run:

    discover  ->  resolve  ->  download  ->  verify  ->  bucket upload  ->  state commit
    listings      direct URL   to workdir     PK magic     HF bucket         apk/archive/state.db

Storage model
-------------
  binaries   Hugging Face bucket (default sacreblue/apk), object key
             "<source>/<YYYY-MM>/<slug>__<label>". Public URL:
             https://huggingface.co/buckets/<bucket>/resolve/<key>
             Uploads go through HfApi.batch_bucket_files and are size-verified
             by reading the metadata back.
  state      apk/archive/state.db, committed back to the repo by the workflow.
             Rows survive runs, so a crash costs nothing and nothing is
             re-downloaded twice.
  workdir    apk/archive/work/, deleted after every upload. A runner is ephemeral,
             so resume is within-run (HTTP Range) only.
  central    optional, see central.py: $CENTRAL_URL + $CENTRAL_TOKEN move all
             state to a central server (lease-based job claiming, live
             commits, workers on any machine). Unset = local git state.db.

Politeness
----------
The whole point is to crawl slowly and not get the sources angry:

  * one item at a time (no thread pool)
  * --delay seconds of sleep between items (default 20)
  * --limit items per run (default 6) and --max-gb bytes per run (default 6)
  * discovery is page-bounded (--discover-pages, default 2)
  * a disk guard stops the run below 2 GiB free

Sources
-------
  an1        an1dl.resolve()        direct files.an1.* URL, ~2 pages
  rockmods   rockmodsdl zinc flow   3 x 10 s counters per variant, so
                                    --max-variants 1 is the sane CI default
  apkvision  apkdl ApkVision        static anchor behind a cosmetic timer
  liteapks   apkdl LiteApks         data-link + btoa(btoa(now+3h)) token
  modyolo    apkdl Modyolo          needs a cf_clearance bound to the runner's
                                    IP. Off by default; --allow-modyolo opts in
                                    and expects MODYOLO_COOKIE.
  5play      modsdl.files_5play     app -> /en/download page -> R2/5playdisk APK
  androeed   modsdl.files_androeed  app -> /download?id -> p.androeed.io token APK
  fdroid     sitemap + api/v1       package page -> suggested version APK (direct)

CLI
---
    python3 apk/scripts/apkarchive.py status
    python3 apk/scripts/apkarchive.py discover --sources an1,apkvision --discover-pages 2
    python3 apk/scripts/apkarchive.py run --limit 3 --max-gb 2 --no-upload   # local smoke
    python3 apk/scripts/apkarchive.py run --sources an1,rockmods,apkvision,liteapks
    python3 apk/scripts/apkarchive.py run --source-schedule             # CI rotation
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from curl_cffi import requests as cffi
except ImportError:
    print("error: needs curl_cffi (pip install 'curl_cffi>=0.7')", file=sys.stderr)
    raise SystemExit(1)

STATE = ROOT / "archive" / "state.db"
WORK = Path(os.environ.get("APK_WORKDIR") or (ROOT / "archive" / "work"))
LOG = ROOT / "archive" / "runs.log"
HF_BUCKET = os.environ.get("HF_BUCKET", "sacreblue/apk")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
ALL_SOURCES = ["an1", "rockmods", "apkvision", "liteapks", "modyolo",
               "5play", "androeed", "fdroid"]
MIN_FREE = 2 * 1024**3
APK_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")

SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (
    id           INTEGER PRIMARY KEY,
    source       TEXT NOT NULL,
    slug         TEXT NOT NULL,
    url          TEXT NOT NULL,
    name         TEXT,
    version      TEXT,
    status       TEXT NOT NULL DEFAULT 'new',
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_error   TEXT,
    discovered_at INTEGER,
    updated_at   INTEGER,
    UNIQUE(source, slug)
);
CREATE INDEX IF NOT EXISTS idx_apps_todo ON apps(status, source, id);
CREATE TABLE IF NOT EXISTS files (
    id           INTEGER PRIMARY KEY,
    app_id       INTEGER NOT NULL REFERENCES apps(id),
    label        TEXT NOT NULL,
    url          TEXT,
    referer      TEXT,
    path         TEXT,
    bytes        INTEGER,
    sha256       TEXT,
    status       TEXT NOT NULL DEFAULT 'pending',
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_error   TEXT,
    asset_tag    TEXT,
    asset_name   TEXT,
    created_at   INTEGER,
    updated_at   INTEGER,
    UNIQUE(app_id, label)
);
CREATE INDEX IF NOT EXISTS idx_files_status ON files(status);
CREATE INDEX IF NOT EXISTS idx_files_sha ON files(sha256);
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY,
    started_at  INTEGER,
    finished_at INTEGER,
    sources     TEXT,
    discovered  INTEGER DEFAULT 0,
    resolved    INTEGER DEFAULT 0,
    downloaded  INTEGER DEFAULT 0,
    uploaded    INTEGER DEFAULT 0,
    failed      INTEGER DEFAULT 0,
    bytes       INTEGER DEFAULT 0,
    note        TEXT
);
"""


_INIT_LOCK = threading.Lock()
_INIT_DONE = False


def _init_state():
    """Create/upgrade the schema once, before any worker opens a connection."""
    global _INIT_DONE
    if _INIT_DONE:
        return
    with _INIT_LOCK:
        if _INIT_DONE:
            return
        STATE.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(STATE, timeout=60)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(files)")}
        if "referer" not in cols:
            c.execute("ALTER TABLE files ADD COLUMN referer TEXT")
        c.commit()
        c.close()
        _INIT_DONE = True


@contextmanager
def db():
    """A short-lived connection per operation, safe to use from worker threads."""
    _init_state()
    c = sqlite3.connect(STATE, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=60000")
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def checkpoint():
    """Fold the WAL back into state.db so the file CI commits is complete."""
    with db() as c:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")

# --------------------------------------------------------------------------
# state backends: local sqlite (committed to git) or central server (HTTP)
# --------------------------------------------------------------------------
def _worker_id() -> str:
    try:
        host = socket.gethostname()
    except Exception:
        host = "worker"
    return f"{host}-{os.getpid()}"


class LocalBackend:
    central = False
    lease_id = None
    worker = _worker_id()

    def pick(self, requested, auto):
        if not auto:
            return requested
        with db() as c:
            rows = c.execute("SELECT sources, finished_at FROM runs WHERE finished_at IS NOT NULL "
                             "ORDER BY id DESC LIMIT 20").fetchall()
        seen = set()
        for r in rows:
            seen.update((r["sources"] or "").split(","))
        missing = [s for s in requested if s not in seen]
        if missing:
            return missing[:2]
        last = rows[0]["sources"].split(",") if rows else []
        rotated = [s for s in requested if s not in last] or requested
        return rotated[:2]

    def run_start(self, sources, note):
        with db() as c:
            rid = c.execute("INSERT INTO runs(started_at,sources,note) VALUES(?,?,?)",
                            (now(), ",".join(sources), note or "")).lastrowid
            c.commit()
        return rid

    def run_finish(self, rid, totals):
        with db() as c:
            c.execute("UPDATE runs SET finished_at=?, discovered=?, resolved=?, downloaded=?, "
                      "uploaded=?, failed=?, bytes=? WHERE id=?",
                      (now(), totals["discovered"], totals["resolved"], totals["downloaded"],
                       totals["uploaded"], totals["failed"], totals["bytes"], rid))
            c.commit()

    def discover(self, source, items):
        fresh = 0
        with db() as c:
            for item in items:
                exists = c.execute("SELECT 1 FROM apps WHERE source=? AND slug=?",
                                   (item["source"], item["slug"])).fetchone()
                c.execute(
                    "INSERT INTO apps(source,slug,url,discovered_at,updated_at) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(source,slug) DO UPDATE SET "
                    "url=excluded.url, updated_at=excluded.updated_at",
                    (item["source"], item["slug"], item["url"], now(), now()))
                if not exists:
                    fresh += 1
            c.commit()
        return fresh

    def claim(self, quotas, order, max_attempts, only, dry):
        apps = []
        for src, quota in quotas.items():
            if quota:
                apps.extend(select_apps([src], quota, order, max_attempts, only))
        return None, apps

    def heartbeat(self):
        pass

    def release(self, max_attempts=3):
        pass

    def app_attempt(self, app_id):
        with db() as c:
            c.execute("UPDATE apps SET attempts=attempts+1, updated_at=? WHERE id=?",
                      (now(), app_id))
            c.commit()

    def app_resolve_failed(self, app_id, msg, permanent, max_attempts):
        with db() as c:
            c.execute("UPDATE apps SET status='failed', last_error=?, updated_at=?, "
                      "attempts=CASE WHEN ? THEN ? ELSE attempts END WHERE id=?",
                      (msg, now(), 1 if permanent else 0, max_attempts, app_id))
            c.commit()

    def app_no_files(self, app_id, max_attempts):
        with db() as c:
            c.execute("UPDATE apps SET status='failed', attempts=?, last_error='no files', "
                      "updated_at=? WHERE id=?", (max_attempts, now(), app_id))
            c.commit()

    def app_resolved(self, app_id, variants):
        with db() as c:
            for v in variants:
                c.execute(
                    "INSERT INTO files(app_id,label,url,referer,sha256,status,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,'pending',?,?) ON CONFLICT(app_id,label) DO UPDATE SET "
                    "url=excluded.url, referer=excluded.referer, sha256=excluded.sha256, "
                    "updated_at=excluded.updated_at",
                    (app_id, v["label"][:160], v["url"], v.get("referer"),
                     v.get("sha256"), now(), now()))
            c.execute("UPDATE apps SET status='ready', last_error=NULL, updated_at=? WHERE id=?",
                      (now(), app_id))
            c.commit()
            return c.execute("SELECT * FROM files WHERE app_id=? AND status='pending' ORDER BY id",
                             (app_id,)).fetchall()

    def find_dup(self, sha256, exclude_id):
        with db() as c:
            row = c.execute("SELECT id FROM files WHERE sha256=? AND status='done' AND id!=?",
                            (sha256, exclude_id)).fetchone()
        return row["id"] if row else None

    def file_done(self, file_id, status, nbytes, sha256, asset_tag, asset_name):
        with db() as c:
            c.execute("UPDATE files SET status=?, bytes=?, sha256=?, path=?, "
                      "asset_tag=?, asset_name=?, updated_at=? WHERE id=?",
                      (status, nbytes, sha256, None, asset_tag, asset_name, now(), file_id))
            c.commit()

    def file_failed(self, file_id, msg, max_attempts):
        with db() as c:
            c.execute("UPDATE files SET attempts=attempts+1, last_error=?, updated_at=?, "
                      "status=CASE WHEN attempts+1>=? THEN 'failed' ELSE status END "
                      "WHERE id=?", (msg, now(), max_attempts, file_id))
            c.commit()

    def app_finish(self, app_id, ok_files):
        with db() as c:
            left = c.execute("SELECT COUNT(*) n FROM files WHERE app_id=? AND status='pending'",
                             (app_id,)).fetchone()["n"]
            state = "archived" if left == 0 and ok_files else ("failed" if not ok_files else "ready")
            c.execute("UPDATE apps SET status=?, updated_at=? WHERE id=?", (state, now(), app_id))
            c.commit()
        return state

    def checkpoint(self):
        checkpoint()

    def status_summary(self):
        with db() as c:
            by_src = [dict(r) for r in c.execute(
                "SELECT source, status, COUNT(*) n FROM apps GROUP BY source, status "
                "ORDER BY source, status").fetchall()]
            files = [dict(r) for r in c.execute(
                "SELECT status, COUNT(*) n, COALESCE(SUM(bytes),0) b FROM files GROUP BY status").fetchall()]
            totals = c.execute("SELECT COUNT(*) apps FROM apps").fetchone()["apps"]
            archived = c.execute("SELECT COUNT(*) n, COALESCE(SUM(f.bytes),0) b FROM files f "
                                 "WHERE f.status='done'").fetchone()
            leased = c.execute("SELECT COUNT(*) n FROM apps WHERE status='leased'").fetchone()["n"]
            last = [dict(r) for r in c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 3").fetchall()]
        return {"by_src": by_src, "files": files, "totals": totals,
                "archived": dict(archived), "leased": leased, "recent_runs": last}


class RemoteBackend:
    central = True
    lease_seconds = 1800

    def __init__(self, base_url: str, token: str):
        self.base = base_url.rstrip("/")
        self.token = token or ""
        self.worker = _worker_id()
        self.lease_id = None

    def _call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        # Cloudflare rejects urllib's default UA (error 1010); send a browser UA.
        headers = {"Content-Type": "application/json", "User-Agent": UA}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        last = None
        for attempt in range(1, 5):
            req = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    return json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:300]
                if e.code < 500:
                    raise RuntimeError(f"central {method} {path} HTTP {e.code}: {detail}")
                last = f"HTTP {e.code}: {detail}"
            except Exception as e:
                last = f"{type(e).__name__}: {e}"
            if attempt < 4:
                time.sleep(2 ** attempt)
        raise RuntimeError(f"central {method} {path} failed after retries: {last}")

    def _app(self, path, app_id, **kw):
        return self._call("POST", path, {"lease_id": self.lease_id, "worker": self.worker,
                                         "app_id": app_id, **kw})

    def pick(self, requested, auto):
        if not auto:
            return requested
        return self._call("POST", "/pick", {"requested": requested})["sources"]

    def run_start(self, sources, note):
        return self._call("POST", "/runs/start",
                          {"worker": self.worker, "sources": sources,
                           "note": note or ""})["run_id"]

    def run_finish(self, rid, totals):
        self._call("POST", "/runs/finish", {"run_id": rid, "totals": totals})

    def discover(self, source, items):
        return self._call("POST", "/discover", {"items": items})["fresh"]

    def claim(self, quotas, order, max_attempts, only, dry):
        r = self._call("POST", "/jobs/claim",
                       {"worker": self.worker, "quotas": quotas, "order": order,
                        "max_attempts": max_attempts, "only": only or [],
                        "lease_seconds": self.lease_seconds, "dry": bool(dry)})
        self.lease_id = r.get("lease_id")
        return self.lease_id, r.get("apps") or []

    def heartbeat(self):
        if self.lease_id:
            self._call("POST", "/jobs/heartbeat",
                       {"lease_id": self.lease_id, "worker": self.worker,
                        "lease_seconds": self.lease_seconds})

    def release(self, max_attempts=3):
        if self.lease_id:
            self._call("POST", "/jobs/release",
                       {"lease_id": self.lease_id, "worker": self.worker,
                        "max_attempts": max_attempts})
            self.lease_id = None

    def app_attempt(self, app_id):
        self._app("/apps/attempt", app_id)

    def app_resolve_failed(self, app_id, msg, permanent, max_attempts):
        self._app("/apps/resolve-failed", app_id, error=msg, permanent=permanent,
                  max_attempts=max_attempts)

    def app_no_files(self, app_id, max_attempts):
        self._app("/apps/no-files", app_id, max_attempts=max_attempts)

    def app_resolved(self, app_id, variants):
        files = [{"label": v["label"], "url": v["url"], "referer": v.get("referer"),
                  "sha256": v.get("sha256")} for v in variants]
        return self._app("/apps/resolved", app_id, files=files)["files"]

    def find_dup(self, sha256, exclude_id):
        return self._call("POST", "/files/dup",
                          {"sha256": sha256, "exclude_id": exclude_id}).get("id")

    def file_done(self, file_id, status, nbytes, sha256, asset_tag, asset_name):
        self._call("POST", "/files/result",
                   {"lease_id": self.lease_id, "worker": self.worker, "file_id": file_id,
                    "status": status, "bytes": nbytes, "sha256": sha256,
                    "asset_tag": asset_tag, "asset_name": asset_name})

    def file_failed(self, file_id, msg, max_attempts):
        self._call("POST", "/files/result",
                   {"lease_id": self.lease_id, "worker": self.worker, "file_id": file_id,
                    "status": "failed", "error": msg, "max_attempts": max_attempts})

    def app_finish(self, app_id, ok_files):
        return self._app("/apps/finish", app_id, ok_files=ok_files)["state"]

    def checkpoint(self):
        pass

    def status_summary(self):
        return self._call("GET", "/status")


BACKEND = LocalBackend()


def use_central(url: str, token: str):
    global BACKEND
    BACKEND = RemoteBackend(url, token)


class Budget:
    """Thread-safe byte budget shared by all workers."""

    def __init__(self, cap: int):
        self.cap = cap
        self.used = 0
        self.lock = threading.Lock()

    def remaining(self) -> int:
        with self.lock:
            return max(0, self.cap - self.used)

    def add(self, n: int) -> int:
        with self.lock:
            self.used += n
            return self.used


class AbortRun(RuntimeError):
    pass


SOURCE_LIMITS = {"an1": 6, "apkvision": 6, "liteapks": 4, "rockmods": 2,
                 "modyolo": 1, "5play": 6, "androeed": 3, "fdroid": 6}
# androeed gets only 3 lanes: one file alone pulled 29.7 MB/s (16 conns),
# while 6 lanes sustained just ~11 MB/s aggregate over a 20-file batch —
# beyond a few lanes the origin's per-IP throttle only tightens.
# rockmods spends ~30 s per counter and yields little; give it a slice so it
# cannot stretch a whole run (the fast sources finish in ~3 minutes).
SOURCE_APP_CAP = {"rockmods": 8}
SOURCE_MINUTES = {"rockmods": 15}
# Beast (VPS) profile: wide lanes where the origin can take it. androeed stays
# low (its throttle tightens with parallelism) and rockmods stays counter-bound.
BEAST_LIMITS = {"an1": 16, "apkvision": 16, "liteapks": 12, "rockmods": 4,
                "modyolo": 2, "5play": 16, "androeed": 6, "fdroid": 24}
BEAST_APP_CAP = {"rockmods": 32}
BEAST_MINUTES = {"rockmods": 120}
SEG_MIN = 4 * 1024**2
# 16 lanes x conns segments can all be live at once; more streams help a lot
# on per-connection-throttled CDNs (androeed caps a stream around 2-3 MB/s).
SEG_SEM = threading.Semaphore(256)


def mbps(n: int, seconds: float) -> float:
    return n / 1e6 / max(seconds, 0.001)


def now() -> int:
    return int(time.time())


def log(msg: str):
    line = f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def human(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def safe_name(s: str, limit: int = 180) -> str:
    s = unquote(s)
    s = re.sub(r'[\\/:*?"<>|]+', "_", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] or "file"


def normalize_slug(url: str) -> str:
    p = urlparse(url)
    parts = [x for x in p.path.split("/") if x]
    tail = parts[-1] if parts else re.sub(r"\W+", "-", url)[-40:]
    return tail.replace(".html", "") or "unknown"


# --------------------------------------------------------------------------
# discovery
# --------------------------------------------------------------------------
def discover_an1(pages: int) -> list[dict]:
    import an1dl
    out = []
    for cat in ("games", "programmy"):
        try:
            for u in an1dl.listing(cat, range(1, pages + 1)):
                out.append({"source": "an1", "url": u, "slug": normalize_slug(u)})
        except Exception as e:
            log(f"  discover an1/{cat}: {type(e).__name__}: {e}")
    return out


def discover_rockmods(pages: int) -> list[dict]:
    import rockmodsdl
    out = []
    for kind in ("apps", "games"):
        try:
            for u in rockmodsdl.listing(kind, range(1, pages + 1)):
                out.append({"source": "rockmods", "url": rockmodsdl.BASE + u,
                            "slug": normalize_slug(u)})
        except Exception as e:
            log(f"  discover rockmods/{kind}: {type(e).__name__}: {e}")
    return out


def discover_apkvision(pages: int) -> list[dict]:
    import apkdl
    s = apkdl.session()
    out, seen = [], set()
    try:
        idx = s.get("https://apkvision.org/sitemap_index.xml", timeout=30,
                    headers={"User-Agent": UA}).text
        maps = [u for u in re.findall(r"<loc>([^<]+)</loc>", idx) if "post-sitemap" in u]
        for sm in maps[:pages]:
            xml = s.get(sm, timeout=30, headers={"User-Agent": UA}).text
            for u in re.findall(r"<loc>([^<]+)</loc>", xml):
                if "/app/" in u and u not in seen:
                    seen.add(u)
                    out.append({"source": "apkvision", "url": u, "slug": normalize_slug(u)})
            time.sleep(0.5)
    except Exception as e:
        log(f"  discover apkvision: {type(e).__name__}: {e}")
    return out


def discover_liteapks(pages: int) -> list[dict]:
    import apkdl
    s = apkdl.session()
    out, seen = [], set()
    for kind in ("apps", "games"):
        for p in range(1, pages + 1):
            try:
                r = s.get(f"https://liteapks.com/{kind}?page={p}", timeout=30,
                          headers={"User-Agent": UA})
                for m in re.finditer(r'href="(?:https://liteapks\.com)?/([a-z0-9\-]+)\.html"', r.text):
                    slug = m.group(1)
                    if slug in seen or slug in ("apk-downloader", "about", "contact", "dmca"):
                        continue
                    seen.add(slug)
                    out.append({"source": "liteapks",
                                "url": f"https://liteapks.com/{slug}.html", "slug": slug})
            except Exception as e:
                log(f"  discover liteapks/{kind} p{p}: {type(e).__name__}")
            time.sleep(0.4)
    return out


def discover_modyolo(pages: int) -> list[dict]:
    import apkdl
    s = apkdl.session()
    out, seen = [], set()
    for kind in ("apps", "games"):
        for p in range(1, pages + 1):
            try:
                url = f"https://www.modyolo.com/{kind}" + (f"/page/{p}" if p > 1 else "")
                r = s.get(url, timeout=30, headers={"User-Agent": UA})
                for slug in re.findall(r'https://(?:www\.)?modyolo\.com/([a-z0-9\-]+)\.html', r.text):
                    if slug in seen:
                        continue
                    seen.add(slug)
                    out.append({"source": "modyolo",
                                "url": f"https://www.modyolo.com/{slug}.html", "slug": slug})
            except Exception as e:
                log(f"  discover modyolo/{kind} p{p}: {type(e).__name__}")
            time.sleep(0.4)
    return out


def discover_5play(pages: int) -> list[dict]:
    import modsdl
    out, seen = [], set()
    for p in range(1, pages + 1):
        try:
            for u in modsdl.listing_5play(p):
                slug = normalize_slug(u)
                if slug in seen:
                    continue
                seen.add(slug)
                out.append({"source": "5play", "url": u, "slug": slug})
        except Exception as e:
            log(f"  discover 5play p{p}: {type(e).__name__}: {e}")
        time.sleep(0.4)
    return out


def discover_androeed(pages: int) -> list[dict]:
    import modsdl
    out = []
    try:
        for u in modsdl.listing_androeed(pages):
            out.append({"source": "androeed", "url": u, "slug": normalize_slug(u)})
    except Exception as e:
        log(f"  discover androeed: {type(e).__name__}: {e}")
    return out


def discover_fdroid(pages: int) -> list[dict]:
    # pages is ignored: the sitemap lists every package in one fetch.
    # Package ids are case-sensitive, so no normalize_slug here.
    import apkdl
    s = apkdl.session()
    out, seen = [], set()
    try:
        xml = s.get("https://f-droid.org/sitemap.xml", timeout=60,
                    headers={"User-Agent": UA}).text
        for pkg in re.findall(r"<loc>https://f-droid\.org/packages/([^<]+)/</loc>", xml):
            if pkg in seen:
                continue
            seen.add(pkg)
            out.append({"source": "fdroid",
                        "url": f"https://f-droid.org/packages/{pkg}/",
                        "slug": pkg})
    except Exception as e:
        log(f"  discover fdroid: {type(e).__name__}: {e}")
    return out


DISCOVER = {
    "an1": discover_an1,
    "rockmods": discover_rockmods,
    "apkvision": discover_apkvision,
    "liteapks": discover_liteapks,
    "modyolo": discover_modyolo,
    "5play": discover_5play,
    "androeed": discover_androeed,
    "fdroid": discover_fdroid,
}


def cmd_discover(sources: list, pages: int) -> dict:
    total = 0
    for src in sources:
        found = DISCOVER[src](pages)
        fresh = BACKEND.discover(src, found)
        log(f"  discovered {src}: {len(found)} seen, {fresh} new")
        total += fresh
    return {"discovered": total}


# --------------------------------------------------------------------------
# resolution: source -> [{label, url, referer, filetype, size_hint}]
# --------------------------------------------------------------------------
def resolve_an1(url: str, max_variants: int) -> list[dict]:
    import an1dl
    rel = an1dl.resolve(url)
    out = []
    for f in rel.files[:max_variants]:
        out.append({"label": f.get("filename") or f["url"].rsplit("/", 1)[-1],
                    "url": f["url"], "referer": url,
                    "filetype": (f["url"].rsplit(".", 1)[-1] if "." in f["url"] else "apk")[:6]})
    return out


def resolve_rockmods(url: str, max_variants: int) -> list[dict]:
    import rockmodsdl
    kind, slug = rockmodsdl.normalize_slug(url)
    rel = rockmodsdl.parse_app(rockmodsdl.fetch(f"{rockmodsdl.BASE}/{kind}/{slug}"), kind, slug)
    page_url = rel.download_url()
    variants = rockmodsdl.parse_variants(rockmodsdl.fetch(page_url))[:max_variants]
    out = []
    for v in variants:
        share = rockmodsdl.resolve_share(v.token or "")
        rec = rockmodsdl.Zinc(verbose=False, pause=None).resolve(share)
        out.append({"label": v.label or (v.token or "file")[:12],
                    "url": rec["download_link"], "referer": page_url,
                    "filetype": "apk", "size_hint": v.size})
    return out


def resolve_apkdl(source: str, url: str, max_variants: int) -> list[dict]:
    import apkdl
    site = apkdl.SITES[source]
    if source == "modyolo":
        ck = os.environ.get("MODYOLO_COOKIE", "").strip()
        if ck:
            apkdl._COOKIES = apkdl.parse_cookie_string(ck)
            apkdl._UA_OVERRIDE = os.environ.get("MODYOLO_UA") or apkdl._UA_OVERRIDE
    rel = site.release(url)
    files = []
    for v in rel.variants:
        try:
            files.extend(site.variant_files(v, referer=rel.url))
        except apkdl.NeedsClearance:
            raise
        except apkdl.FetchError as e:
            log(f"    variant skipped: {e}")
    out = []
    for f in files[:max_variants]:
        if not f.url:
            continue
        out.append({"label": f.label or "file", "url": f.url,
                    "referer": f.page or url,
                    "filetype": f.file_type or "apk", "size_hint": f.size})
    return out


def resolve_modsdl(source: str, url: str, max_variants: int) -> list[dict]:
    import modsdl
    files = modsdl.RESOLVERS[source](url)
    return files[:max_variants]


_FDROID_INDEX = None
_FDROID_INDEX_FAILED_AT = 0.0
_FDROID_INDEX_LOCK = threading.Lock()


def _fdroid_index() -> dict | None:
    """Suggested-version map for every F-Droid package from one index fetch.

    Replaces 5,145 per-package API calls (seconds of latency each, and they
    hammer f-droid.org from the worker IP) with a single index-v1 download.
    Returns None on failure (10-min cooldown) so callers fall back to the API.
    """
    global _FDROID_INDEX, _FDROID_INDEX_FAILED_AT
    if _FDROID_INDEX is not None:
        return _FDROID_INDEX
    with _FDROID_INDEX_LOCK:
        if _FDROID_INDEX is not None:
            return _FDROID_INDEX
        if time.time() - _FDROID_INDEX_FAILED_AT < 600:
            return None
        try:
            r = _session().get("https://f-droid.org/repo/index-v1.json", timeout=300,
                               headers={"User-Agent": UA})
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            d = json.loads(r.content)
        except Exception as e:
            _FDROID_INDEX_FAILED_AT = time.time()
            log(f"  fdroid: index fetch failed ({type(e).__name__}: {e}); "
                "falling back to per-package API")
            return None
        out = {}
        pkgs = d.get("packages") or {}
        for app in d.get("apps") or []:
            pkg = app.get("packageName")
            versions = pkgs.get(pkg) or []
            if not pkg or not versions:
                continue
            try:
                want = int(app.get("suggestedVersionCode"))
            except Exception:
                want = None
            chosen = next((v for v in versions if v.get("versionCode") == want), None)
            if chosen is None:
                chosen = max(versions, key=lambda v: v.get("versionCode") or 0)
            out[pkg] = {
                "versionName": str(chosen.get("versionName") or chosen.get("versionCode")),
                "apkName": chosen.get("apkName") or f"{pkg}_{chosen.get('versionCode')}.apk",
                "size": chosen.get("size"),
                "sha256": chosen.get("hash") if chosen.get("hashType") == "sha256" else None,
            }
        del d
        _FDROID_INDEX = out
        log(f"  fdroid: index loaded ({len(out)} packages, sha256 hints enabled)")
        return out


def resolve_fdroid(url: str, max_variants: int) -> list[dict]:
    import apkdl
    import modsdl
    pkg = unquote(url.rstrip("/").rsplit("/", 1)[-1])
    idx = _fdroid_index()
    if idx is not None:
        ent = idx.get(pkg)
        if ent is None:
            raise modsdl.EmptyApp(f"fdroid: no such package {pkg}")
        vn = ent["versionName"].replace("/", "-")
        return [{"label": f"v{vn}.apk",
                 "url": f"https://f-droid.org/repo/{ent['apkName']}",
                 "referer": url, "filetype": "apk",
                 "size_hint": ent["size"], "sha256": ent["sha256"]}]
    s = apkdl.session()
    r = s.get(f"https://f-droid.org/api/v1/packages/{pkg}", timeout=30,
              headers={"User-Agent": UA, "Accept": "application/json"})
    if r.status_code == 404:
        raise modsdl.EmptyApp(f"fdroid: no such package {pkg}")
    if r.status_code != 200:
        raise apkdl.FetchError(f"fdroid: API HTTP {r.status_code} for {pkg}")
    try:
        d = json.loads(r.text)
    except Exception as e:
        raise apkdl.FetchError(f"fdroid: bad API JSON for {pkg}: {e}")
    pkgs = d.get("packages") or []
    if not pkgs:
        raise modsdl.EmptyApp(f"fdroid: no versions for {pkg}")
    want = d.get("suggestedVersionCode")
    chosen = next((x for x in pkgs if x.get("versionCode") == want), None)
    if chosen is None:
        chosen = max(pkgs, key=lambda x: x.get("versionCode") or 0)
    vc = chosen["versionCode"]
    vn = str(chosen.get("versionName") or vc).replace("/", "-")
    return [{"label": f"v{vn}.apk",
             "url": f"https://f-droid.org/repo/{pkg}_{vc}.apk",
             "referer": url, "filetype": "apk"}]


RESOLVERS = {"an1": resolve_an1, "rockmods": resolve_rockmods,
             "apkvision": lambda u, n: resolve_apkdl("apkvision", u, n),
             "liteapks": lambda u, n: resolve_apkdl("liteapks", u, n),
             "modyolo": lambda u, n: resolve_apkdl("modyolo", u, n),
             "5play": lambda u, n: resolve_modsdl("5play", u, n),
             "androeed": lambda u, n: resolve_modsdl("androeed", u, n),
             "fdroid": resolve_fdroid}


# --------------------------------------------------------------------------
# download + verify
# --------------------------------------------------------------------------
def _session():
    import apkdl
    return apkdl.session()


class RangeUnsupported(RuntimeError):
    pass


class RateLimited(RuntimeError):
    def __init__(self, wait: int):
        super().__init__(f"HTTP 429 (retry in {wait}s)")
        self.wait = wait


def _probe_size(url: str, headers: dict, timeout: int = 30) -> int | None:
    """Total size when the server honours Range, else None."""
    try:
        r = _session().get(url, headers={**headers, "Range": "bytes=0-0"},
                           timeout=timeout, stream=True, allow_redirects=True)
    except Exception:
        return None
    try:
        if r.status_code != 206:
            return None
        cr = r.headers.get("Content-Range", "")
        if "/" not in cr:
            return None
        total = cr.rsplit("/", 1)[-1]
        return int(total) if total.isdigit() else None
    finally:
        r.close()


def _fetch_segment(url: str, headers: dict, start: int, end: int, path: Path):
    want = end - start + 1
    have = path.stat().st_size if path.exists() else 0
    if have >= want:
        return
    last = None
    for attempt in range(1, 4):
        try:
            h = dict(headers)
            h["Range"] = f"bytes={start + have}-{end}"
            with SEG_SEM:
                r = _session().get(url, headers=h, timeout=600, stream=True,
                                   allow_redirects=True)
                try:
                    if r.status_code == 416 and have >= want:
                        return
                    if r.status_code == 429:
                        raise RateLimited(min(int(r.headers.get("Retry-After") or 10), 30))
                    if r.status_code == 200:
                        raise RangeUnsupported("server ignored Range")
                    if r.status_code != 206:
                        raise RuntimeError(f"HTTP {r.status_code}")
                    with path.open("ab") as f:
                        for chunk in r.iter_content(1 << 20):
                            if not chunk:
                                break
                            f.write(chunk)
                            have += len(chunk)
                            if have >= want:
                                break
                finally:
                    r.close()
            if have >= want:
                return
            raise RuntimeError(f"short segment {have}/{want}")
        except RangeUnsupported:
            raise
        except RateLimited as e:
            last = e
            if attempt == 3:
                break
            time.sleep(e.wait)
        except Exception as e:
            last = e
            if attempt == 3:
                break
            time.sleep(2 * attempt)
    raise RuntimeError(f"segment failed: {last}")


def _download_segmented(url: str, dest: Path, referer: str | None,
                        conns: int, timeout: int = 600) -> dict | None:
    """Parallel Range download. None when the file/source is unsuitable."""
    import apkdl
    headers = apkdl._headers(referer, url)
    headers["Accept"] = "*/*"
    total = _probe_size(url, headers)
    if not total or total < SEG_MIN or conns < 2:
        return None
    n = max(2, min(conns, total // (2 * 1024**2)))
    size = total // n
    segs = []
    for i in range(n):
        start = i * size
        end = total - 1 if i == n - 1 else (i + 1) * size - 1
        segs.append((start, end, dest.with_suffix(dest.suffix + f".seg{i}")))
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with ThreadPoolExecutor(max_workers=n, thread_name_prefix="seg") as ex:
            futs = [ex.submit(_fetch_segment, url, headers, s, e, p)
                    for s, e, p in segs]
            for f in as_completed(futs):
                f.result()
        h = hashlib.sha256()
        with dest.open("wb") as out:
            for _, _, part in segs:
                with part.open("rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        out.write(chunk)
                        h.update(chunk)
        got = dest.stat().st_size
        if got != total:
            raise RuntimeError(f"short segmented read: {got} of {total}")
        return {"bytes": got, "sha256": h.hexdigest()}
    finally:
        for _, _, part in segs:
            part.unlink(missing_ok=True)


def download(url: str, dest: Path, referer: str | None = None,
             timeout: int = 600, conns: int = 1, progress: bool = True) -> dict:
    """Stream to dest, resuming within the run. Uses Range segments when possible."""
    if conns > 1:
        try:
            seg = _download_segmented(url, dest, referer, conns, timeout)
            if seg:
                return seg
        except RangeUnsupported:
            pass
        except Exception as e:
            log(f"    segmented failed: {type(e).__name__}: {e}; falling back")
            dest.unlink(missing_ok=True)
    import apkdl
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    start = part.stat().st_size if part.exists() else 0
    headers = apkdl._headers(referer, url)
    headers["Accept"] = "*/*"
    if start:
        headers["Range"] = f"bytes={start}-"
    for attempt in (1, 2, 3):
        r = _session().get(url, headers=headers, timeout=timeout, stream=True,
                           allow_redirects=True)
        if r.status_code != 429:
            break
        wait = min(int(r.headers.get("Retry-After") or 10), 30)
        r.close()
        if attempt == 3:
            raise RuntimeError("HTTP 429 (gave up)")
        time.sleep(wait)
    if r.status_code == 416 and start:            # already complete
        r.close()
        return {"bytes": start, "sha256": _sha256(part)}
    if r.status_code not in (200, 206):
        body = r.content[:120] if hasattr(r, "content") else b""
        r.close()
        raise RuntimeError(f"HTTP {r.status_code} {body!r}")
    if r.status_code == 200 and start:            # server ignored Range
        start = 0
        part.unlink(missing_ok=True)
    expected = None
    cr = r.headers.get("Content-Range")
    if cr and "/" in cr:
        expected = int(cr.split("/")[-1])
    elif r.headers.get("Content-Length"):
        expected = start + int(r.headers["Content-Length"])

    h = hashlib.sha256()
    if start:
        with part.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    total = start
    last = 0.0
    with part.open("ab" if start else "wb") as f:
        for chunk in r.iter_content(1 << 20):
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            total += len(chunk)
            if progress and time.time() - last > 5:
                last = time.time()
                pct = f"{total * 100 / expected:.0f}%" if expected else ""
                print(f"\r    {human(total)}" + (f" / {human(expected)} {pct}" if expected else ""),
                      end="", file=sys.stderr, flush=True)
    if progress:
        print(file=sys.stderr)
    r.close()
    if expected and total != expected:
        raise RuntimeError(f"short read: {total} of {expected}")
    part.replace(dest)
    return {"bytes": total, "sha256": h.hexdigest()}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_apk(path: Path) -> str | None:
    """Return None when the file looks like a real package, else a reason."""
    if not path.exists():
        return "missing"
    size = path.stat().st_size
    # Some legitimate F-Droid packages are only tens of KB; the PK-magic
    # check below is the real guard, this just catches stubs/truncations.
    if size < 8 * 1024:
        return f"too small ({size} B)"
    with path.open("rb") as f:
        head = f.read(4)
    if head not in APK_MAGIC:
        if head.lstrip().startswith(b"<"):
            return "html page instead of a package"
        return f"bad magic {head!r}"
    return None


# --------------------------------------------------------------------------
# upload to a Hugging Face bucket
# --------------------------------------------------------------------------
def asset_prefix(source: str, when: int | None = None) -> str:
    """Object key prefix inside the bucket: <source>/<YYYY-MM>."""
    d = datetime.fromtimestamp(when or now(), tz=timezone.utc)
    return f"{source}/{d:%Y-%m}"


def bucket_upload(path: Path, remote_path: str) -> str | None:
    """Upload one file to the HF bucket and return its public URL.

    Uses HfApi.batch_bucket_files, the documented bucket writer, then reads
    the size back so a truncated upload cannot be recorded as archived.
    None when no token is configured (local --no-upload runs).
    """
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token:
        return None
    try:
        from huggingface_hub import HfApi
    except ImportError as e:
        raise RuntimeError("needs huggingface_hub (pip install huggingface_hub)") from e

    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    api = HfApi(token=token)
    last = None
    for attempt in (1, 2, 3, 4):
        try:
            api.batch_bucket_files(HF_BUCKET, add=[(str(path), remote_path)])
            meta = api.get_bucket_file_metadata(HF_BUCKET, remote_path)
            if meta.size != path.stat().st_size:
                raise RuntimeError(f"size mismatch: bucket {meta.size} != local {path.stat().st_size}")
            return (f"https://huggingface.co/buckets/{HF_BUCKET}/resolve/"
                    f"{quote(remote_path, safe='/')}")
        except Exception as e:
            last = e
            text = str(e)
            if "401" in text or "Unauthorized" in text or "403" in text:
                raise RuntimeError(f"bucket upload auth failed: {text[:300]}") from e
            time.sleep(5 * attempt)
    raise RuntimeError(f"bucket upload failed: {type(last).__name__}: {last}")


def bucket_stats() -> dict | None:
    token = os.environ.get("HF_TOKEN", "").strip()
    try:
        from huggingface_hub import HfApi
        info = HfApi(token=token or None).bucket_info(HF_BUCKET)
        return {"bucket": info.id, "private": info.private,
                "files": getattr(info, "total_files", None), "bytes": getattr(info, "size", None)}
    except Exception:
        return None


def disk_free() -> int:
    # Measure where downloads actually land (WORK may be redirected to a
    # big /tmp via $APK_WORKDIR on machines with a small repo disk).
    p = WORK
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


# --------------------------------------------------------------------------
# the run loop
# --------------------------------------------------------------------------
def select_apps(sources: list[str], limit: int, order: str, max_attempts: int,
                only: list[str] | None = None) -> list:
    # 'ready' means a previous run stopped mid-app: resume its pending files.
    q = ("SELECT * FROM apps WHERE status IN ('new','failed','ready') "
         "AND (status='ready' OR attempts < ?) "
         "AND source IN (%s) " % ",".join("?" * len(sources)))
    params: list = [max_attempts, *sources]
    if only:
        q += "AND slug IN (%s) " % ",".join("?" * len(only))
        params.extend(only)
    q += "ORDER BY id " + ("DESC" if order == "newest" else "ASC") + " LIMIT ?"
    params.append(limit)
    with db() as c:
        return c.execute(q, params).fetchall()


def process_app(row, max_variants: int, upload: bool, keep: bool,
                budget: Budget, dry_run: bool, conns: int = 1,
                progress: bool = True, max_attempts: int = 3) -> dict:
    src, url, app_id = row["source"], row["url"], row["id"]
    out = {"resolved": 0, "downloaded": 0, "uploaded": 0, "failed": 0, "bytes": 0}

    if dry_run:
        # resolve only: touch nothing, so a dry run never burns an attempt
        log(f"  [{src}] {row['slug'][:60]}  (dry run)")
        try:
            variants = RESOLVERS[src](url, max_variants)
        except Exception as e:
            log(f"    resolve failed: {type(e).__name__}: {e}")
            return out | {"failed": 1}
        for v in variants:
            log(f"    would fetch {v['label'][:60]}  {v['url'][:90]}")
        return out | {"resolved": len(variants)}

    log(f"  [{src}] {row['slug'][:60]}  attempt {row['attempts'] + 1}")

    BACKEND.app_attempt(app_id)

    try:
        if src == "modyolo" and not os.environ.get("MODYOLO_COOKIE"):
            raise RuntimeError("modyolo needs MODYOLO_COOKIE on a runner (cf_clearance is IP-bound)")
        variants = RESOLVERS[src](url, max_variants)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"[:400]
        log(f"    resolve failed: {msg}")
        BACKEND.app_resolve_failed(app_id, msg, type(e).__name__ == "EmptyApp",
                                       max_attempts)
        out["failed"] += 1
        return out

    if not variants:
        BACKEND.app_no_files(app_id, max_attempts)
        out["failed"] += 1
        return out

    out["resolved"] = len(variants)
    files = BACKEND.app_resolved(app_id, variants)
    sizes_by_label = {v["label"][:160]: v.get("size_hint") for v in variants}

    ok_files = 0
    for f in files:
        if budget.remaining() <= 0:
            log("    byte cap reached; stopping this app")
            break
        if disk_free() < MIN_FREE:
            # In-flight lanes free space as their uploads land and temp
            # files are deleted; wait for headroom instead of aborting
            # (and burning this app's attempt) on transient pressure.
            waited = 0
            while disk_free() < MIN_FREE and waited < 600:
                time.sleep(5)
                waited += 5
            if disk_free() < MIN_FREE:
                raise AbortRun("disk guard: under 2 GiB free")
        if f["sha256"]:
            # Resolver supplied a sha256 (e.g. F-Droid index): if the bucket
            # state already has these bytes under another file, skip the
            # download entirely.
            try:
                pre_dup = BACKEND.find_dup(f["sha256"], f["id"])
            except Exception:
                pre_dup = None
            if pre_dup:
                want = sizes_by_label.get(f["label"])
                log(f"    duplicate of file {pre_dup} (pre-known sha256); "
                    "not downloading")
                BACKEND.file_done(f["id"], "dup", want or 0, f["sha256"], None, None)
                budget.add(want or 0)
                ok_files += 1
                continue
        try:
            dest = WORK / src / f"{app_id}-{safe_name(f['label'], 120)}"
            if not dest.suffix:
                dest = dest.with_suffix(".bin")
            if dry_run:
                log(f"    would fetch {f['url'][:90]}")
                continue
            log(f"    fetching {f['label'][:70]}")
            t0 = time.time()
            got = download(f["url"], dest, referer=f["referer"],
                           conns=conns, progress=progress)
            dl_s = time.time() - t0
            problem = verify_apk(dest)
            if problem:
                dest.unlink(missing_ok=True)
                raise RuntimeError(f"verify: {problem}")

            dup_id = BACKEND.find_dup(got["sha256"], f["id"])
            asset_url = None
            prefix = asset_prefix(src)
            asset_name = safe_name(f"{row['slug']}__{f['label']}", 180)
            remote = f"{prefix}/{asset_name}"
            if dup_id:
                log(f"    duplicate of file {dup_id}; not uploading "
                    f"({got['bytes']/1e6:.0f} MB dl {mbps(got['bytes'], dl_s):.1f} MB/s)")
                status = "dup"
            else:
                if upload:
                    t1 = time.time()
                    asset_url = bucket_upload(dest, remote)
                    up_s = time.time() - t1
                    if not asset_url:
                        raise RuntimeError("HF_TOKEN unset; refusing to mark archived")
                    log(f"    uploaded -> {HF_BUCKET}/{remote} "
                        f"({got['bytes']/1e6:.0f} MB dl {mbps(got['bytes'], dl_s):.1f} MB/s "
                        f"up {mbps(got['bytes'], up_s):.1f} MB/s)")
                else:
                    log(f"    downloaded {got['bytes']/1e6:.0f} MB "
                        f"at {mbps(got['bytes'], dl_s):.1f} MB/s")
                status = "done"
            BACKEND.file_done(f["id"], status, got["bytes"], got["sha256"],
                              prefix if (upload and not dup_id) else None,
                              remote if (upload and not dup_id) else None)
            out["downloaded"] += 1
            out["uploaded"] += 1 if asset_url else 0
            out["bytes"] += got["bytes"]
            budget.add(got["bytes"])
            ok_files += 1
            if not keep:
                dest.unlink(missing_ok=True)
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"[:400]
            log(f"    file failed: {msg}")
            BACKEND.file_failed(f["id"], msg, max_attempts)
            out["failed"] += 1

    BACKEND.app_finish(app_id, ok_files)
    return out


def cmd_run(args) -> dict:
    global SEG_SEM
    import apkdl
    ck = os.environ.get("APKDL_COOKIE_FILE")
    if ck and Path(ck).exists():
        apkdl._COOKIES = apkdl.load_cookies(ck)
        apkdl._UA_OVERRIDE = apkdl.load_ua(ck)

    # Profile resolution: unset flags fall back per profile. CI (default)
    # keeps the polite runner settings; --beast (VPS) goes wide and loops.
    beast = bool(getattr(args, "beast", False)) or os.environ.get("APK_PROFILE") == "vps"
    args.beast = beast
    args.loop = bool(getattr(args, "loop", False)) or beast
    if args.limit is None:
        args.limit = 1000 if beast else 250
    if args.max_gb is None:
        args.max_gb = 1_000_000_000.0 if beast else 80.0
    if args.max_minutes is None:
        args.max_minutes = 0 if beast else 240
    if args.delay is None:
        args.delay = 0.0 if beast else 1.0
    if args.concurrency is None:
        args.concurrency = 64 if beast else 16
    if args.conns is None:
        args.conns = 16 if beast else 12
    if beast:
        SEG_SEM = threading.Semaphore(1024)
        log("beast mode: VPS profile (wide lanes, loop until drained)")

    requested = [s for s in args.sources.split(",") if s in ALL_SOURCES]
    if args.allow_modyolo and "modyolo" not in requested:
        requested.append("modyolo")
    if not args.allow_modyolo:
        requested = [s for s in requested if s != "modyolo"]
    if not requested:
        raise SystemExit("no usable sources selected")
    sources = BACKEND.pick(requested, args.source_schedule)
    if args.source_schedule:
        log(f"source schedule picked: {','.join(sources)}")

    rid = BACKEND.run_start(sources, args.note or "")

    totals = {"discovered": 0, "resolved": 0, "downloaded": 0, "uploaded": 0,
              "failed": 0, "bytes": 0}
    if args.discover:
        d = cmd_discover(sources, args.discover_pages)
        totals["discovered"] = d["discovered"]

    only = [x.strip() for x in (args.only or "").split(",") if x.strip()]
    # Split the limit across sources so a fresh backlog in one source cannot
    # starve the other source in the same run. In central mode this claim
    # leases the whole batch (the heartbeat thread below keeps it alive and
    # main()'s finally releases whatever was not finished).
    base, extra = divmod(max(0, args.limit), max(1, len(sources)))
    quotas = {}
    for i, src in enumerate(sources):
        quota = base + (1 if i < extra else 0)
        if quota:
            quotas[src] = quota
    _, apps = BACKEND.claim(quotas, args.order, args.max_attempts, only, args.dry_run)
    totals["claimed"] = len(apps)
    eff_limits = BEAST_LIMITS if beast else SOURCE_LIMITS
    eff_caps = BEAST_APP_CAP if beast else SOURCE_APP_CAP
    eff_minutes = BEAST_MINUTES if beast else SOURCE_MINUTES
    stop_hb = None
    if BACKEND.central and BACKEND.lease_id:
        stop_hb = threading.Event()

        def _hb():
            while not stop_hb.wait(240):
                try:
                    BACKEND.heartbeat()
                except Exception as e:
                    log(f"  central heartbeat failed: {e}")

        threading.Thread(target=_hb, daemon=True, name="central-hb").start()
    concurrency = max(1, args.concurrency)
    conns = max(1, args.conns)
    cap_label = "unlimited" if args.max_gb >= 1e8 else f"{args.max_gb} GiB"
    log(f"run {rid}: {len(apps)} app(s) from {','.join(sources)} "
        f"(limit {args.limit}, cap {cap_label}, delay {args.delay}s, "
        f"concurrency {concurrency}, conns {conns})")
    budget = Budget(int(args.max_gb * 1024**3))
    deadline = time.time() + args.max_minutes * 60 if args.max_minutes else float("inf")
    stop = threading.Event()
    keys = ("resolved", "downloaded", "uploaded", "failed", "bytes")

    if concurrency == 1:
        for i, row in enumerate(apps, 1):
            if budget.remaining() <= 0:
                log("global byte cap reached")
                break
            if time.time() > deadline:
                log("time budget reached")
                break
            got = process_app(row, args.max_variants, not args.no_upload, args.keep,
                              budget, args.dry_run, conns, progress=True,
                              max_attempts=args.max_attempts)
            for k in keys:
                totals[k] += got[k]
            if i < len(apps):
                time.sleep(args.delay)
    else:
        # One pool per source: a slow source can only occupy its own lanes, so
        # rockmods' 90 s counters never starve the fast sources.
        groups: dict[str, list] = {}
        for row in apps:
            groups.setdefault(row["source"], []).append(row)
        split = max(1, concurrency // max(1, len(groups)))
        results: list[dict] = []
        results_lock = threading.Lock()

        def run_source(src, rows):
            cap = eff_caps.get(src)
            if cap and len(rows) > cap:
                log(f"  source {src}: capped to {cap} of {len(rows)} apps this run")
                rows = rows[:cap]
            limit = max(1, min(eff_limits.get(src, 2), split))
            local = {k: 0 for k in keys}
            started_src = time.time()
            src_deadline = started_src + (eff_minutes.get(src) or args.max_minutes or 10**9) * 60
            log(f"  source {src}: {len(rows)} app(s), {limit} lane(s)")
            pending = {}
            with ThreadPoolExecutor(max_workers=limit, thread_name_prefix=src) as ex:
                it = iter(rows)
                while True:
                    while not stop.is_set() and len(pending) < limit:
                        row = next(it, None)
                        if row is None:
                            break
                        if budget.remaining() <= 0:
                            log("global byte cap reached")
                            stop.set()
                            break
                        if time.time() > deadline:
                            log("time budget reached")
                            stop.set()
                            break
                        if time.time() > src_deadline:
                            log(f"  source {src}: time slice reached")
                            break
                        pending[ex.submit(process_app, row, args.max_variants,
                                          not args.no_upload, args.keep, budget,
                                          args.dry_run, conns, False,
                                          args.max_attempts)] = row
                        if args.delay:
                            time.sleep(args.delay)
                    if not pending:
                        break
                    done, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for fut in done:
                        row = pending.pop(fut)
                        try:
                            got = fut.result()
                        except AbortRun as e:
                            log(f"    abort: {e}")
                            stop.set()
                            continue
                        except Exception as e:
                            log(f"    worker failed [{row['slug'][:40]}]: "
                                f"{type(e).__name__}: {e}")
                            local["failed"] += 1
                            continue
                        for k in keys:
                            local[k] += got[k]
            log(f"  source {src} done: dl={local['downloaded']} up={local['uploaded']} "
                f"fail={local['failed']} {human(local['bytes'])} "
                f"in {time.time() - started_src:.0f}s")
            with results_lock:
                results.append(local)

        threads = [threading.Thread(target=run_source, args=(src, rows),
                                    name=f"src-{src}")
                   for src, rows in groups.items()]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for local in results:
            for k in keys:
                totals[k] += local[k]

    if stop_hb is not None:
        stop_hb.set()
    if BACKEND.central and BACKEND.lease_id:
        try:
            BACKEND.release(args.max_attempts)
        except Exception as e:
            log(f"  central release failed (leases will expire): {e}")
    BACKEND.run_finish(rid, totals)
    BACKEND.checkpoint()
    if not args.keep:
        shutil.rmtree(WORK, ignore_errors=True)
    log(f"done: {json.dumps(totals)}")
    return totals


def cmd_status() -> dict:
    s = BACKEND.status_summary()
    by_src, files = s["by_src"], s["files"]
    totals, archived, last = s["totals"], s["archived"], s["recent_runs"]
    if BACKEND.central:
        print(f"central: {BACKEND.base}  (worker {BACKEND.worker}, "
              f"leased apps: {s.get('leased', 0)})")
    else:
        print(f"state: {STATE}  ({STATE.stat().st_size if STATE.exists() else 0} B)")
    print(f"apps:  {totals}")
    for r in by_src:
        print(f"  {r['source']:10s} {r['status']:10s} {r['n']:6d}")
    print("files:")
    for r in files:
        print(f"  {r['status']:10s} {r['n']:6d}  {human(r['b'])}")
    print(f"archived bytes: {human(archived['b'])}")
    st = bucket_stats()
    if st:
        print(f"bucket: {st['bucket']}  files={st['files']}  "
              f"size={human(st['bytes'])}  private={st['private']}")
    print("recent runs:")
    for r in last:
        dur = (r["finished_at"] or now()) - (r["started_at"] or now())
        print(f"  #{r['id']} {r['sources']} {dur}s  dl={r['downloaded']} up={r['uploaded']} "
              f"fail={r['failed']} {human(r['bytes'])}")
    return {"apps": totals, "archived_bytes": archived["b"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="slow APK archiver for CI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    central_p = argparse.ArgumentParser(add_help=False)
    central_p.add_argument("--central-url", default="",
                           help="central server URL (default $CENTRAL_URL)")
    central_p.add_argument("--central-token", default="",
                           help="central bearer token (default $CENTRAL_TOKEN)")

    d = sub.add_parser("discover", parents=[central_p],
                       help="walk listings and record new apps")
    d.add_argument("--sources", default=",".join(ALL_SOURCES))
    d.add_argument("--discover-pages", type=int, default=2)

    r = sub.add_parser("run", parents=[central_p],
                       help="discover (optional), resolve, download, upload")
    r.add_argument("--sources", default=",".join(ALL_SOURCES))
    r.add_argument("--source-schedule", action="store_true",
                   help="pick the two least recently used sources")
    r.add_argument("--allow-modyolo", action="store_true")
    r.add_argument("--limit", type=int, default=None,
                   help="apps per run (beast: 1000, ci: 250)")
    r.add_argument("--max-gb", type=float, default=None,
                   help="byte cap per batch (beast: unlimited, ci: 80)")
    r.add_argument("--max-minutes", type=int, default=None,
                   help="wall minutes per batch (beast: unlimited, ci: 240)")
    r.add_argument("--max-variants", type=int, default=1)
    r.add_argument("--max-attempts", type=int, default=3)
    r.add_argument("--delay", type=float, default=None,
                   help="seconds between dispatches (beast: 0, ci: 1)")
    r.add_argument("--concurrency", type=int, default=None,
                   help="apps processed in parallel (beast: 64, ci: 16)")
    r.add_argument("--conns", type=int, default=None,
                   help="Range connections per file (beast: 16, ci: 12)")
    r.add_argument("--discover", action="store_true", default=True)
    r.add_argument("--no-discover", dest="discover", action="store_false")
    r.add_argument("--discover-pages", type=int, default=2)
    r.add_argument("--order", choices=["newest", "oldest"], default="newest")
    r.add_argument("--no-upload", action="store_true")
    r.add_argument("--keep", action="store_true")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--only", default="", help="comma list of slugs to force")
    r.add_argument("--note", default="")
    r.add_argument("--beast", action="store_true",
                   help="VPS profile: wide lanes/conns, uncapped batches, loop until drained")
    r.add_argument("--loop", action="store_true",
                   help="keep claiming batches until the queue is drained")

    s = sub.add_parser("status", parents=[central_p], help="print state summary")

    a = ap.parse_args(argv)
    central_url = getattr(a, "central_url", "") or os.environ.get("CENTRAL_URL", "")
    central_token = getattr(a, "central_token", "") or os.environ.get("CENTRAL_TOKEN", "")
    if central_url:
        use_central(central_url.strip(), central_token.strip())
        log(f"central mode: {BACKEND.base} as {BACKEND.worker}")
    if a.cmd == "status":
        cmd_status()
        return 0
    if a.cmd == "discover":
        cmd_discover([x for x in a.sources.split(",") if x in ALL_SOURCES], a.discover_pages)
        return 0
    try:
        while True:
            totals = cmd_run(a)
            if a.dry_run or not getattr(a, "loop", False):
                break
            if not totals or not totals.get("claimed"):
                log("queue drained; worker exiting")
                break
            # Subsequent batches skip discovery: re-upserting every known
            # row each batch burned the central DB's daily write quota.
            a.discover = False
            time.sleep(2)
    finally:
        if BACKEND.central and BACKEND.lease_id:
            try:
                BACKEND.release(a.max_attempts)
            except Exception as e:
                log(f"  central release failed (leases will expire): {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
