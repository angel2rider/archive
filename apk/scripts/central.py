#!/usr/bin/env python3
"""central.py - central state server for apkarchive workers.

One server owns the canonical state.db and commits every worker report the
moment it arrives (SQLite WAL). Workers (GitHub Actions, a VM, a laptop)
never touch the database file: they claim a batch of apps under a lease,
heartbeat to keep it, and report attempts/files/results back over HTTP.
A crashed worker's lease expires and its apps flow back into the queue
automatically - nothing is lost and no two workers process the same app.

Run it:

    python3 apk/scripts/central.py serve --db ~/apk-central/state.db \
        --host 0.0.0.0 --port 8765

    # workers then use:
    CENTRAL_URL=http://<host>:8765 CENTRAL_TOKEN=<token> \
        python3 apk/scripts/apkarchive.py run --sources fdroid,5play

The database file is the same schema apkarchive.py uses locally, so you can
seed a fresh server from the repo state with a plain copy:

    cp apk/archive/state.db ~/apk-central/state.db

Auth is a single bearer token (--token, $CENTRAL_TOKEN, or an auto-generated
<db>.token file with 0600 perms). Bind to 127.0.0.1 (default) unless a
reverse proxy or --cert/--key terminates TLS in front of it.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import sqlite3
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "1"

# Mirrors SCHEMA in apkarchive.py (kept byte-compatible on purpose: a repo
# state.db can be copied in as the seed, and vice versa).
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
    path         TEXT,
    bytes        INTEGER,
    sha256       TEXT,
    status       TEXT NOT NULL DEFAULT 'pending',
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_error   TEXT,
    asset_tag    TEXT,
    asset_name   TEXT,
    created_at   INTEGER,
    updated_at   INTEGER, referer TEXT,
    UNIQUE(app_id, label)
);
CREATE INDEX IF NOT EXISTS idx_files_sha ON files(sha256, status);
CREATE TABLE IF NOT EXISTS leases (
    lease_id   TEXT PRIMARY KEY,
    owner      TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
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

LEASE_COLS = (("lease_id", "TEXT"), ("lease_owner", "TEXT"),
              ("lease_expires_at", "INTEGER"))


def now() -> int:
    return int(time.time())


class ApiError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status
        self.msg = msg


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        c = self._connect()
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            cols = {r[1] for r in c.execute("PRAGMA table_info(apps)")}
            for name, typ in LEASE_COLS:
                if name not in cols:
                    c.execute(f"ALTER TABLE apps ADD COLUMN {name} {typ}")
            fcols = {r[1] for r in c.execute("PRAGMA table_info(files)")}
            if "referer" not in fcols:
                c.execute("ALTER TABLE files ADD COLUMN referer TEXT")
            c.commit()
        finally:
            c.close()

    def _connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=60)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA busy_timeout=60000")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    # -- lease bookkeeping -------------------------------------------------
    def reap(self, c) -> int:
        """Return expired leases to the queue ('ready' if files are pending)."""
        expired = [r[0] for r in c.execute(
            "SELECT lease_id FROM leases WHERE expires_at<?", (now(),)).fetchall()]
        n = 0
        for i in range(0, len(expired), 400):
            chunk = expired[i:i + 400]
            cur = c.execute(
                "UPDATE apps SET lease_id=NULL, lease_owner=NULL, lease_expires_at=NULL, "
                "status=CASE WHEN EXISTS(SELECT 1 FROM files f WHERE f.app_id=apps.id "
                "AND f.status='pending') THEN 'ready' ELSE 'new' END, updated_at=? "
                "WHERE lease_id IN (%s) AND status IN ('leased','ready')"
                % ",".join("?" * len(chunk)), [now(), *chunk])
            n += cur.rowcount
        if expired:
            c.execute("DELETE FROM leases WHERE expires_at<?", (now(),))
        cur = c.execute(
            "UPDATE apps SET lease_id=NULL, lease_owner=NULL, lease_expires_at=NULL, "
            "status=CASE WHEN EXISTS(SELECT 1 FROM files f WHERE f.app_id=apps.id "
            "AND f.status='pending') THEN 'ready' ELSE 'new' END, updated_at=? "
            "WHERE lease_id IS NOT NULL AND lease_expires_at IS NOT NULL "
            "AND lease_expires_at<? AND status IN ('leased','ready') "
            "AND lease_id NOT IN (SELECT lease_id FROM leases)",
            (now(), now()))
        return n + cur.rowcount

    @staticmethod
    def _clear_lease(c, app_id: int, status: str):
        c.execute("UPDATE apps SET status=?, lease_id=NULL, lease_owner=NULL, "
                  "lease_expires_at=NULL, updated_at=? WHERE id=?",
                  (status, now(), app_id))

    @staticmethod
    def _check_lease(c, app_id: int, lease_id, worker: str):
        row = c.execute("SELECT lease_id, lease_owner FROM apps WHERE id=?",
                        (app_id,)).fetchone()
        if row is None or row["lease_id"] != lease_id or row["lease_owner"] != worker:
            raise ApiError(409, f"app {app_id} is not leased to {worker} under {lease_id}")

    # -- endpoints (each takes a connection + parsed body) -----------------
    def pick(self, c, body):
        requested = body.get("requested") or []
        rows = c.execute("SELECT sources FROM runs WHERE finished_at IS NOT NULL "
                         "ORDER BY id DESC LIMIT 20").fetchall()
        seen = set()
        for r in rows:
            seen.update((r["sources"] or "").split(","))
        missing = [s for s in requested if s not in seen]
        if missing:
            return {"sources": missing[:2]}
        last = rows[0]["sources"].split(",") if rows else []
        rotated = [s for s in requested if s not in last] or requested
        return {"sources": rotated[:2]}

    def run_start(self, c, body):
        cur = c.execute("INSERT INTO runs(started_at,sources,note) VALUES(?,?,?)",
                        (now(), ",".join(body.get("sources") or []),
                         body.get("note") or ""))
        c.commit()
        return {"run_id": cur.lastrowid}

    def run_finish(self, c, body):
        t = body.get("totals") or {}
        c.execute("UPDATE runs SET finished_at=?, discovered=?, resolved=?, downloaded=?, "
                  "uploaded=?, failed=?, bytes=? WHERE id=?",
                  (now(), t.get("discovered", 0), t.get("resolved", 0),
                   t.get("downloaded", 0), t.get("uploaded", 0), t.get("failed", 0),
                   t.get("bytes", 0), body.get("run_id")))
        c.commit()
        return {"ok": True}

    def discover(self, c, body):
        items = body.get("items") or []
        fresh = 0
        for item in items:
            exists = c.execute("SELECT 1 FROM apps WHERE source=? AND slug=?",
                               (item["source"], item["slug"])).fetchone()
            c.execute(
                "INSERT INTO apps(source,slug,url,discovered_at,updated_at) "
                "VALUES(?,?,?,?,?) ON CONFLICT(source,slug) DO UPDATE SET "
                "url=excluded.url, updated_at=excluded.updated_at "
                "WHERE apps.url <> excluded.url",
                (item["source"], item["slug"], item["url"], now(), now()))
            if not exists:
                fresh += 1
        c.commit()
        return {"seen": len(items), "fresh": fresh}

    def status(self, c, body):
        self.reap(c)
        c.commit()
        by_src = [dict(r) for r in c.execute(
            "SELECT source, status, COUNT(*) n FROM apps GROUP BY source, status "
            "ORDER BY source, status").fetchall()]
        files = [dict(r) for r in c.execute(
            "SELECT status, COUNT(*) n, COALESCE(SUM(bytes),0) b FROM files "
            "GROUP BY status").fetchall()]
        totals = c.execute("SELECT COUNT(*) apps FROM apps").fetchone()["apps"]
        archived = c.execute("SELECT COUNT(*) n, COALESCE(SUM(f.bytes),0) b "
                             "FROM files f WHERE f.status='done'").fetchone()
        leased = c.execute("SELECT COUNT(*) n FROM apps WHERE status='leased'"
                           ).fetchone()["n"]
        recent = [dict(r) for r in c.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT 3").fetchall()]
        return {"by_src": by_src, "files": files, "totals": totals,
                "archived": dict(archived), "leased": leased, "recent_runs": recent}

    def claim(self, c, body):
        self.reap(c)
        quotas = body.get("quotas") or {}
        only = body.get("only") or []
        max_attempts = int(body.get("max_attempts") or 3)
        ttl = int(body.get("lease_seconds") or 1800)
        dry = bool(body.get("dry"))
        order = "DESC" if body.get("order") == "newest" else "ASC"
        lease_id = None if dry else secrets.token_hex(8)
        worker = body.get("worker") or "?"
        apps = []
        for src, quota in quotas.items():
            quota = int(quota)
            if quota <= 0:
                continue
            q = ("SELECT * FROM apps WHERE status IN ('new','failed','ready') "
                 "AND (status='ready' OR attempts < ?) AND lease_id IS NULL "
                 "AND source=? ")
            params = [max_attempts, src]
            if only:
                q += "AND slug IN (%s) " % ",".join("?" * len(only))
                params.extend(only)
            q += f"ORDER BY id {order} LIMIT ?"
            params.append(quota)
            rows = c.execute(q, params).fetchall()
            for r in rows:
                if not dry:
                    c.execute("UPDATE apps SET status='leased', lease_id=?, "
                              "lease_owner=?, lease_expires_at=?, updated_at=? WHERE id=?",
                              (lease_id, worker, now() + ttl, now(), r["id"]))
                apps.append({k: r[k] for k in
                             ("id", "source", "slug", "url", "attempts", "status")})
        if not dry and apps:
            c.execute("INSERT INTO leases(lease_id,owner,expires_at,created_at) "
                      "VALUES(?,?,?,?) ON CONFLICT(lease_id) DO UPDATE SET "
                      "owner=excluded.owner, expires_at=excluded.expires_at",
                      (lease_id, worker, now() + ttl, now()))
        c.commit()
        return {"lease_id": lease_id, "apps": apps}

    def heartbeat(self, c, body):
        ttl = int(body.get("lease_seconds") or 1800)
        # One row per batch: extending a lease is 1 write, not 1 per app.
        cur = c.execute("UPDATE leases SET expires_at=? WHERE lease_id=? AND owner=?",
                        (now() + ttl, body.get("lease_id"), body.get("worker")))
        if cur.rowcount == 0:  # legacy claim predating the leases table
            cur = c.execute("UPDATE apps SET lease_expires_at=? WHERE lease_id=? "
                            "AND lease_owner=? AND status IN ('leased','ready')",
                            (now() + ttl, body.get("lease_id"), body.get("worker")))
        c.commit()
        return {"ok": cur.rowcount > 0, "extended": cur.rowcount}

    def release(self, c, body):
        max_attempts = int(body.get("max_attempts") or 3)
        rows = c.execute("SELECT id, attempts FROM apps WHERE lease_id=? "
                         "AND lease_owner=? AND lease_id IS NOT NULL",
                         (body.get("lease_id"), body.get("worker"))).fetchall()
        for r in rows:
            pend = c.execute("SELECT COUNT(*) n FROM files WHERE app_id=? "
                             "AND status='pending'",
                             (r["id"],)).fetchone()["n"]
            status = "ready" if pend else ("failed" if (r["attempts"] or 0) >= max_attempts
                                            else "new")
            self._clear_lease(c, r["id"], status)
        c.execute("DELETE FROM leases WHERE lease_id=? AND owner=?",
                  (body.get("lease_id"), body.get("worker")))
        c.commit()
        return {"released": len(rows)}

    def app_attempt(self, c, body):
        self._check_lease(c, body["app_id"], body.get("lease_id"), body.get("worker"))
        c.execute("UPDATE apps SET attempts=attempts+1, updated_at=? WHERE id=?",
                  (now(), body["app_id"]))
        c.commit()
        att = c.execute("SELECT attempts FROM apps WHERE id=?",
                        (body["app_id"],)).fetchone()["attempts"]
        return {"attempts": att}

    def app_resolve_failed(self, c, body):
        self._check_lease(c, body["app_id"], body.get("lease_id"), body.get("worker"))
        if body.get("permanent"):
            c.execute("UPDATE apps SET status='failed', last_error=?, attempts=?, "
                      "updated_at=? WHERE id=?",
                      (str(body.get("error") or "")[:400],
                       int(body.get("max_attempts") or 3), now(), body["app_id"]))
        else:
            c.execute("UPDATE apps SET status='failed', last_error=?, updated_at=? "
                      "WHERE id=?",
                      (str(body.get("error") or "")[:400], now(), body["app_id"]))
        self._clear_lease(c, body["app_id"], "failed")
        c.commit()
        return {"ok": True}

    def app_no_files(self, c, body):
        self._check_lease(c, body["app_id"], body.get("lease_id"), body.get("worker"))
        c.execute("UPDATE apps SET status='failed', attempts=?, last_error='no files', "
                  "updated_at=? WHERE id=?",
                  (int(body.get("max_attempts") or 3), now(), body["app_id"]))
        self._clear_lease(c, body["app_id"], "failed")
        c.commit()
        return {"ok": True}

    def app_resolved(self, c, body):
        self._check_lease(c, body["app_id"], body.get("lease_id"), body.get("worker"))
        for v in body.get("files") or []:
            c.execute(
                "INSERT INTO files(app_id,label,url,referer,sha256,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,'pending',?,?) ON CONFLICT(app_id,label) DO UPDATE SET "
                "url=excluded.url, referer=excluded.referer, sha256=excluded.sha256, "
                "updated_at=excluded.updated_at",
                (body["app_id"], v["label"][:160], v["url"], v.get("referer"),
                 v.get("sha256"), now(), now()))
        c.execute("UPDATE apps SET status='ready', last_error=NULL, updated_at=? "
                  "WHERE id=?", (now(), body["app_id"]))
        c.commit()
        rows = c.execute("SELECT * FROM files WHERE app_id=? AND status='pending' "
                         "ORDER BY id", (body["app_id"],)).fetchall()
        return {"files": [{k: r[k] for k in ("id", "label", "url", "referer", "sha256",
                                                  "status")} for r in rows]}

    def file_dup(self, c, body):
        row = c.execute("SELECT id FROM files WHERE sha256=? AND status='done' AND id!=?",
                        (body.get("sha256"), body.get("exclude_id") or -1)).fetchone()
        return {"id": row["id"] if row else None}

    def file_result(self, c, body):
        f = c.execute("SELECT app_id FROM files WHERE id=?",
                      (body["file_id"],)).fetchone()
        if f is None:
            raise ApiError(404, f"no file {body.get('file_id')}")
        self._check_lease(c, f["app_id"], body.get("lease_id"), body.get("worker"))
        if body.get("status") == "failed":
            c.execute("UPDATE files SET attempts=attempts+1, last_error=?, updated_at=?, "
                      "status=CASE WHEN attempts+1>=? THEN 'failed' ELSE status END "
                      "WHERE id=?",
                      (str(body.get("error") or "")[:400], now(),
                       int(body.get("max_attempts") or 3), body["file_id"]))
        else:
            c.execute("UPDATE files SET status=?, bytes=?, sha256=?, path=NULL, "
                      "asset_tag=?, asset_name=?, updated_at=? WHERE id=?",
                      (body.get("status"), body.get("bytes"), body.get("sha256"),
                       body.get("asset_tag"), body.get("asset_name"), now(),
                       body["file_id"]))
        c.commit()
        return {"ok": True}

    def app_finish(self, c, body):
        self._check_lease(c, body["app_id"], body.get("lease_id"), body.get("worker"))
        left = c.execute("SELECT COUNT(*) n FROM files WHERE app_id=? "
                         "AND status='pending'",
                         (body["app_id"],)).fetchone()["n"]
        ok_files = int(body.get("ok_files") or 0)
        state = "archived" if left == 0 and ok_files else ("failed" if not ok_files
                                                           else "ready")
        self._clear_lease(c, body["app_id"], state)
        c.commit()
        return {"state": state}


ROUTES = {
    ("POST", "/pick"): Store.pick,
    ("POST", "/runs/start"): Store.run_start,
    ("POST", "/runs/finish"): Store.run_finish,
    ("POST", "/discover"): Store.discover,
    ("POST", "/jobs/claim"): Store.claim,
    ("POST", "/jobs/heartbeat"): Store.heartbeat,
    ("POST", "/jobs/release"): Store.release,
    ("POST", "/apps/attempt"): Store.app_attempt,
    ("POST", "/apps/resolve-failed"): Store.app_resolve_failed,
    ("POST", "/apps/no-files"): Store.app_no_files,
    ("POST", "/apps/resolved"): Store.app_resolved,
    ("POST", "/files/dup"): Store.file_dup,
    ("POST", "/files/result"): Store.file_result,
    ("POST", "/apps/finish"): Store.app_finish,
}


def make_handler(store: Store, token: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _send(self, status: int, obj: dict):
            data = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8", "replace"))

        def _authed(self) -> bool:
            got = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            return hmac.compare_digest(got, token)

        def _dispatch(self, method: str):
            started = time.time()
            try:
                path = self.path.split("?", 1)[0]
                if method == "GET" and path == "/health":
                    return self._send(200, {"ok": True, "version": VERSION})
                if not self._authed():
                    return self._send(401, {"error": "unauthorized"})
                with store.lock:
                    c = store._connect()
                    try:
                        if method == "GET" and path == "/status":
                            return self._send(200, store.status(c, {}))
                        fn = ROUTES.get((method, path))
                        if fn is None:
                            return self._send(404, {"error": f"no route {method} {path}"})
                        return self._send(200, fn(store, c, self._body()))
                    finally:
                        c.close()
            except ApiError as e:
                return self._send(e.status, {"error": e.msg})
            except Exception as e:  # keep the server alive on bad input
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})
            finally:
                print(f"{method} {self.path} -> {time.time() - started:.2f}s",
                      flush=True)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    return Handler


def resolve_token(db_path: Path, given: str | None) -> str:
    if given:
        return given
    env = os.environ.get("CENTRAL_TOKEN", "").strip()
    if env:
        return env
    tokfile = db_path.with_suffix(db_path.suffix + ".token")
    if tokfile.exists():
        return tokfile.read_text().strip()
    token = secrets.token_hex(24)
    tokfile.parent.mkdir(parents=True, exist_ok=True)
    tokfile.write_text(token + "\n")
    tokfile.chmod(0o600)
    print(f"generated token -> {tokfile} (keep it secret)")
    return token


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="central state server for apkarchive workers")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="serve the central DB over HTTP")
    s.add_argument("--db", default=os.environ.get("CENTRAL_DB", "apk-central/state.db"))
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--token", default=None)
    s.add_argument("--cert", default=None)
    s.add_argument("--key", default=None)
    a = ap.parse_args(argv)

    db_path = Path(a.db)
    store = Store(db_path)
    token = resolve_token(db_path, a.token)
    server = ThreadingHTTPServer((a.host, a.port), make_handler(store, token))
    if a.cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(a.cert, a.key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
    scheme = "https" if a.cert else "http"
    print(f"central v{VERSION} listening on {scheme}://{a.host}:{a.port}  db={db_path}",
          flush=True)
    print("worker example: CENTRAL_URL=" f"{scheme}://<host>:{a.port} "
          "CENTRAL_TOKEN=<token> python3 apk/scripts/apkarchive.py run "
          "--sources fdroid,5play", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())