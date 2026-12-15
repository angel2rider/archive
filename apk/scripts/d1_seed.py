#!/usr/bin/env python3
"""d1_seed.py - snapshot a local state.db into chunked D1 SQL files.

The git-committed state.db stays the seed source; this converts it to
upsert statements for `wrangler d1 execute --remote --file=...`.
Re-running is safe when no worker holds a lease (status leased=0):
rows are upserted by id and lease fields are cleared.

    python3 apk/scripts/d1_seed.py --db apk/archive/state.db --out /tmp/d1seed
    for f in /tmp/d1seed/*.sql; do
      wrangler d1 execute apk-central --remote --file="$f"
    done
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

CHUNK = 400


def lit(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def rows_as_sql(cur, table, cols, extra: str = "") -> list[str]:
    out = []
    update = ", ".join(f"{c}=excluded.{c}" for c in cols if c != "id")
    for r in cur.execute(f"SELECT {','.join(cols)} FROM {table} ORDER BY id"):
        vals = ",".join(lit(v) for v in r)
        out.append(f"INSERT INTO {table}({','.join(cols)}) VALUES({vals}) "
                   f"ON CONFLICT(id) DO UPDATE SET {update}{extra};")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="state.db -> chunked D1 seed SQL")
    ap.add_argument("--db", default="apk/archive/state.db")
    ap.add_argument("--out", default="/tmp/d1seed")
    a = ap.parse_args()

    c = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    pending = {r[0] for r in c.execute(
        "SELECT DISTINCT app_id FROM files WHERE status='pending'")}
    stmts: list[str] = []

    app_cols = ["id", "source", "slug", "url", "name", "version", "status",
                "attempts", "last_error", "discovered_at", "updated_at"]
    raw_apps = [dict(r) for r in c.execute(
        f"SELECT {','.join(app_cols)} FROM apps ORDER BY id")]
    for r in raw_apps:
        if r["status"] == "leased":  # never import a lease; requeue instead
            r["status"] = "ready" if r["id"] in pending else "new"
        vals = ",".join(lit(r[col]) for col in app_cols)
        upd = ", ".join(f"{col}=excluded.{col}" for col in app_cols if col != "id")
        stmts.append(
            f"INSERT INTO apps({','.join(app_cols)}) VALUES({vals}) "
            f"ON CONFLICT(id) DO UPDATE SET {upd}, lease_id=NULL, "
            f"lease_owner=NULL, lease_expires_at=NULL;")

    file_cols = ["id", "app_id", "label", "url", "path", "bytes", "sha256",
                 "status", "attempts", "last_error", "asset_tag", "asset_name",
                 "created_at", "updated_at", "referer"]
    stmts += rows_as_sql(c, "files", file_cols)
    run_cols = ["id", "started_at", "finished_at", "sources", "discovered",
                "resolved", "downloaded", "uploaded", "failed", "bytes", "note"]
    stmts += rows_as_sql(c, "runs", run_cols)
    c.close()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("seed-*.sql"):
        old.unlink()
    files = []
    for i in range(0, len(stmts), CHUNK):
        p = out / f"seed-{i // CHUNK:03d}.sql"
        p.write_text("\n".join(stmts[i:i + CHUNK]) + "\n")
        files.append(p)
    print(f"{len(stmts)} statements -> {len(files)} files in {out}")
    for f in files:
        print(f"  {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())