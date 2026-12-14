#!/usr/bin/env python3
"""
bulk.py - the mass driver: catalogue -> DDL page -> obfuscated link -> hub ->
direct HTTPS file URL, at scale, with resume and per-host backoff.

Stages per title (each one is independently retryable, results are cached in
queue.db so a re-run never repeats work):

    movies row  ->  plan        (4KHDHub search + file blocks)     -> releases
                ->  decode      (greenmotors ?id= -> hub page)     -> links.hub_url
                ->  resolve     (hub page -> direct file URL)      -> links.direct_url
                ->  fetch       (Range probe or full pull)         -> links.verified

Nothing here touches BitTorrent: every URL it produces is an HTTPS file URL.

    bulk.py --plan-only --limit 50          # build the link map, download nothing
    bulk.py --resolve --limit 200           # get as far as direct URLs
    bulk.py --fetch --limit 5 --max-gb 3    # actually pull small releases
    bulk.py --stats
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import film_pipeline as fp  # noqa: E402

DB = Path(__file__).resolve().parent.parent / "queue.db"
LOCK = threading.Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS releases(
    id INTEGER PRIMARY KEY,
    movie_id INTEGER REFERENCES movies(id),
    file_title TEXT NOT NULL,
    quality TEXT,
    size_text TEXT,
    size_bytes INTEGER DEFAULT 0,
    languages TEXT,
    hub_url TEXT,
    direct_url TEXT,
    host TEXT,
    state TEXT NOT NULL DEFAULT 'planned',   -- planned|decoded|resolved|fetched|failed
    blocker TEXT,
    file_id TEXT,
    updated_at INTEGER,
    UNIQUE(movie_id, file_title)
);
CREATE INDEX IF NOT EXISTS idx_rel_state ON releases(state);
CREATE INDEX IF NOT EXISTS idx_rel_movie ON releases(movie_id);
"""


def db():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    cols = {r[1] for r in c.execute("PRAGMA table_info(releases)")}
    if "src_url" not in cols:      # the original encrypted mediator url, kept so a
        c.execute("ALTER TABLE releases ADD COLUMN src_url TEXT")   # stale token can be re-minted
    return c


def parse_size(txt: str | None) -> int:
    if not txt:
        return 0
    m = float(txt.split()[0])
    return int(m * (2**30 if "GB" in txt.upper() else 2**20))


def stats() -> dict:
    with db() as c:
        rows = c.execute("SELECT state, COUNT(*) n FROM releases GROUP BY state").fetchall()
        hosts = c.execute("SELECT host, COUNT(*) n FROM releases WHERE host IS NOT NULL "
                          "GROUP BY host ORDER BY n DESC LIMIT 8").fetchall()
        tot = c.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
        planned = c.execute("SELECT COUNT(DISTINCT movie_id) FROM releases").fetchone()[0]
    return {"movies_in_catalog": tot, "movies_with_plan": planned,
            "states": {r["state"]: r["n"] for r in rows},
            "top_hosts": {r["host"]: r["n"] for r in hosts}}


# --------------------------------------------------------------------------- stage: plan
def stage_plan(limit: int, workers: int, only_new: bool = True, order: str = "new") -> dict:
    with db() as c:
        q = ("SELECT m.id, m.title FROM movies m ")
        if only_new:
            q += "LEFT JOIN releases r ON r.movie_id=m.id WHERE r.id IS NULL "
        else:
            q += "WHERE 1=1 "
        q += ("ORDER BY CAST(substr(m.title, instr(m.title, '(')+1, 4) AS INTEGER) DESC, m.id "
              if order == "new" else "ORDER BY m.id ")
        q += "LIMIT ?"
        todo = c.execute(q, (limit,)).fetchall()

    def work(row):
        try:
            p = fp.plan(row["title"], None)
        except RuntimeError as e:
            return row["id"], row["title"], str(e), []
        except Exception as e:
            return row["id"], row["title"], f"{type(e).__name__}: {e}", []
        out = []
        for a in p["anchors"]:
            out.append({"file_title": a["file_title"], "quality": a["quality"],
                        "size_text": a["size"], "size_bytes": parse_size(a["size"]),
                        "languages": a["languages"], "hub_url": a["href"],
                        "host": "greenmotors"})
        return row["id"], row["title"], None, out

    ok = bad = 0
    with db() as c, ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, r) for r in todo]
        for f in as_completed(futs):
            mid, title, err, releases = f.result()
            with LOCK:
                if err:
                    bad += 1
                    print(f"  miss {title[:44]:46s} {err[:44]}")
                    continue
                c.executemany(
                    "INSERT INTO releases(movie_id,file_title,quality,size_text,size_bytes,"
                    "languages,hub_url,host,src_url,state,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?, 'planned', ?) "
                    "ON CONFLICT(movie_id,file_title) DO UPDATE SET "
                    "size_bytes=excluded.size_bytes, "
                    "src_url=COALESCE(releases.src_url, excluded.src_url), "
                    "hub_url=CASE WHEN releases.state='planned' THEN excluded.hub_url "
                    "ELSE releases.hub_url END",
                    [(mid, r["file_title"], r["quality"], r["size_text"], r["size_bytes"],
                      r["languages"], r["hub_url"], r["host"], r["hub_url"], int(time.time()))
                     for r in releases])
                ok += 1
    return {"planned": ok, "missed": bad, "titles": len(todo)}


# --------------------------------------------------------------------------- stage: decode
def stage_decode(limit: int, workers: int) -> dict:
    with db() as c:
        todo = c.execute(
            "SELECT id, hub_url FROM releases WHERE state='planned' AND hub_url IS NOT NULL "
            "ORDER BY id LIMIT ?", (limit,)).fetchall()
    try:
        import gmdecrypt
    except ImportError:
        return {"error": "gmdecrypt module missing"}

    def work(row):
        try:
            det = gmdecrypt.decode_details(row["hub_url"])
            return row["id"], det.get("destination"), None
        except Exception as e:
            return row["id"], None, f"{type(e).__name__}: {e}"

    ok = bad = 0
    with db() as c, ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, r) for r in todo]
        for f in as_completed(futs):
            rid, dest, err = f.result()
            with LOCK:
                if dest:
                    host = dest.split("/")[2]
                    c.execute("UPDATE releases SET src_url=COALESCE(src_url,hub_url), hub_url=?, "
                              "host=?, state='decoded', blocker=NULL, updated_at=? WHERE id=?",
                              (dest, host, int(time.time()), rid))
                    c.commit()
                    ok += 1
                else:
                    c.execute("UPDATE releases SET blocker=?, updated_at=? WHERE id=?",
                              (err, int(time.time()), rid))
                    bad += 1
    return {"decoded": ok, "failed": bad}


# --------------------------------------------------------------------------- stage: resolve
def stage_resolve(limit: int, workers: int) -> dict:
    with db() as c:
        todo = c.execute(
            "SELECT id, hub_url, file_title, src_url FROM releases WHERE state='decoded' "
            "ORDER BY id LIMIT ?", (limit,)).fetchall()
    try:
        import hubcloud
    except ImportError:
        return {"error": "hubcloud module missing - run the hubcloud agent's deliverable first"}

    def work(row):
        last = None
        for attempt in (1, 2):
            try:
                got = hubcloud.resolve(row["hub_url"])
                if hasattr(got, "as_dict"):
                    got = got.as_dict()
                return row["id"], dict(got or {}), None
            except Exception as e:
                last = (f"dead_link_on_host: {e}" if "expired" in str(e).lower()
                        else f"{type(e).__name__}: {e}")
                if "expired" not in str(e).lower() or attempt == 2:
                    break
                # the drive token is short lived: re-mint it from the encrypted
                # mediator url and try again before calling it a failure
                try:
                    import gmdecrypt
                    fresh = gmdecrypt.decode_details(row["src_url"])["destination"]
                    if fresh:
                        row = dict(row, hub_url=fresh)
                        # commit on this worker's own connection, then release
                        with db() as cx:
                            cx.execute("UPDATE releases SET hub_url=?, updated_at=? WHERE id=?",
                                       (fresh, int(time.time()), row["id"]))
                            cx.commit()
                except Exception:
                    break
        return row["id"], None, last

    ok = bad = 0
    with db() as c, ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, r) for r in todo]
        for f in as_completed(futs):
            rid, got, err = f.result()
            with LOCK:
                if got and got.get("direct_url"):
                    sz = int(got.get("size") or 0)
                    c.commit()
                    c.execute("UPDATE releases SET direct_url=?, host=?, "
                              "size_bytes=CASE WHEN ?>0 THEN ? ELSE size_bytes END, "
                              "state='resolved', blocker=NULL, updated_at=? WHERE id=?",
                              (got["direct_url"], got.get("host") or "", sz, sz,
                               int(time.time()), rid))
                    ok += 1
                else:
                    c.execute("UPDATE releases SET blocker=?, updated_at=? WHERE id=?",
                              (err or "no_direct_url", int(time.time()), rid))
                    c.commit()
                    bad += 1
    return {"resolved": ok, "failed": bad}


# --------------------------------------------------------------------------- stage: fetch
def stage_fetch(limit: int, workers: int, max_bytes: int, delete: bool) -> dict:
    with db() as c:
        todo = c.execute(
            "SELECT id, file_title, size_bytes, direct_url FROM releases "
            "WHERE state='resolved' AND size_bytes>0 AND size_bytes<=? "
            "ORDER BY size_bytes ASC LIMIT ?", (max_bytes, limit)).fetchall()
    if not todo:
        return {"note": "nothing resolved under the size cap"}

    outdir = Path("downloads")
    outdir.mkdir(exist_ok=True)

    def work(row):
        from fetch_direct import download, ffprobe
        name = "".join(ch if ch.isalnum() or ch in " .-_()[]" else "_"
                       for ch in row["file_title"])[:150]
        dest = outdir / name
        res = download(row["direct_url"], dest, None, None)
        if not res.get("ok"):
            return row["id"], None, f"http_{res.get('status')}"
        head = res["head"]
        ok = (head.startswith(b"\x1aE\xdf\xa3") or b"ftyp" in head) and res["bytes"] > 2**20
        probe = ffprobe(str(dest))
        if ok and probe.get("duration_s", 0) <= 60:
            ok = False
        if delete or not ok:
            try:
                dest.unlink()
            except OSError:
                pass
        return row["id"], {"bytes": res["bytes"], "probe": probe, "ok": ok}, None

    ok = bad = 0
    with db() as c, ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, r) for r in todo]
        for f in as_completed(futs):
            rid, got, err = f.result()
            with LOCK:
                if got and got["ok"]:
                    c.execute("UPDATE releases SET state='fetched', updated_at=? WHERE id=?",
                              (int(time.time()), rid))
                    ok += 1
                else:
                    c.execute("UPDATE releases SET state='failed', blocker=?, updated_at=? "
                              "WHERE id=?", (err or "verify_failed", int(time.time()), rid))
                    bad += 1
    return {"fetched": ok, "failed": bad}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--decode", action="store_true")
    ap.add_argument("--resolve", action="store_true")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--max-gb", type=float, default=3.0)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--order", default="new", choices=["new", "id"])
    a = ap.parse_args()

    if a.stats:
        print(json.dumps(stats(), indent=1))
        return 0
    t0 = time.time()
    if a.plan_only:
        print(json.dumps(stage_plan(a.limit, a.workers, order=a.order), indent=1))
    if a.decode or (not a.plan_only and not a.resolve and not a.fetch):
        print(json.dumps(stage_decode(a.limit * 8, a.workers), indent=1))
    if a.resolve:
        print(json.dumps(stage_resolve(a.limit * 8, a.workers), indent=1))
    if a.fetch:
        print(json.dumps(stage_fetch(a.limit, a.workers,
                                     int(a.max_gb * 2**30), not a.keep), indent=1))
    print(json.dumps(stats(), indent=1))
    print(f"elapsed {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
