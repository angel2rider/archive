#!/usr/bin/env python3
"""Match the lightdl directory index to catalogue films and record the best file.

The directory is small (175 films) but every entry is a bare direct URL, so this is a
name-matching exercise only. Prefer 1080p, then the smallest 720p, capped for sanity.
"""
from __future__ import annotations
import argparse, re, sqlite3, sys, time, unicodedata
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "queue.db"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-gb", type=float, default=3.0)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    c = sqlite3.connect(DB, timeout=60)
    c.execute("PRAGMA journal_mode=WAL")
    # index the directory by normalised "title year"
    idx: dict[str, list] = {}
    for url, film, year, size, q in c.execute(
            "SELECT url, film, year, size_bytes, quality FROM lightdl"):
        idx.setdefault(norm(f"{film} {year}"), []).append((url, film, size, q))

    now = int(time.time())
    n = hit = 0
    for mid, title in c.execute(
            "SELECT id, title FROM movies WHERE title LIKE '%(20%'").fetchall():
        m = re.match(r"^(.*?)\s*\((\d{4})\)", title)
        if not m:
            continue
        cands = idx.get(norm(f"{m.group(1)} {m.group(2)}"))
        if not cands:
            continue
        good = [x for x in cands if x[2] and x[2] <= a.max_gb * 2**30]
        if not good:
            continue
        good.sort(key=lambda x: (0 if x[3] == "1080p" else 1 if x[3] == "720p" else 2, x[2]))
        url, film, size, q = good[0]
        n += 1
        if a.dry:
            continue
        c.execute(
            "INSERT INTO releases(movie_id,file_title,quality,size_text,size_bytes,languages,"
            "hub_url,direct_url,host,state,updated_at,src_url) VALUES(?,?,?,?,?,?,?,?,?,'resolved',?,?) "
            "ON CONFLICT(movie_id,file_title) DO UPDATE SET direct_url=excluded.direct_url, "
            "host=excluded.host, state='resolved', updated_at=excluded.updated_at",
            (mid, film[:120], q or "unknown", f"{size / 2**30:.2f} GiB", size, "",
             url, url, "lightdl", now, "https://dl11.sermoviedown.pw/Movies/"))
        hit += 1
    c.commit()
    print(f"matched films: {n} (written: {hit})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
