#!/usr/bin/env python3
"""Offline coverage: how much of the catalogue can each source actually supply?

Joins src_catalogue (whole source catalogues, crawled once) against movies, using a
year-exact + name-overlap match. Release titles carry noise ("1080p", "Dual Audio",
"WEB-DL", "x264", season markers), so both sides are reduced to name + year first.
"""
from __future__ import annotations
import argparse, re, sqlite3, unicodedata
from collections import Counter, defaultdict
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "queue.db"
NOISE = re.compile(
    r"\b(2160p|1080p|720p|480p|4k|uhd|hdrip|webrip|web[- ]dl|bluray|blu[- ]ray|hdcam|camrip|"
    r"predvd|dvdrip|hdtv|hevc|x265|x264|h264|aac|ac3|ddp?5[ .]1|dd5[ .]1|dts|10bit|"
    r"dual audio|dual|hindi|english|tamil|telugu|malayalam|kannada|esub|esubs|subs|"
    r"softsub|soft|dubbed|uncut|extended|remastered|imax|proper|repack|"
    r"full movie|movie|watch online|download|free|hindi dubbed|multi audio)\b", re.I)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = re.sub(r"&#?\w+;", " ", s)
    s = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    s = NOISE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def name_year(title: str):
    m = re.search(r"\b(19|20)\d{2}\b", title)
    year = int(m.group(0)) if m else None
    return norm(title), year


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-cover", type=float, default=0.6)
    ap.add_argument("--by-decade", action="store_true")
    a = ap.parse_args()

    c = sqlite3.connect(DB)
    movies = [(mid, t) for mid, t in c.execute("SELECT id,title FROM movies")]
    src = c.execute("SELECT source,title,year,url FROM src_catalogue").fetchall()
    # the three catalogues indexed before src_catalogue existed
    for t, cols in (("hblinks", "title,year,link"),
                    ("lightdl", "film,year,url"),
                    ("ms_movies", "title,year,url")):
        try:
            for ttl, yr, u in c.execute(f"SELECT {cols} FROM {t}"):
                src.append((t, ttl, yr, u))
        except sqlite3.Error:
            pass
    have = {r[0] for r in c.execute(
        "SELECT DISTINCT movie_id FROM releases WHERE state='resolved'")}

    # index sources by (name, year)
    idx = defaultdict(list)
    for s, t, y, u in src:
        nm, yr = name_year(t or "")
        yr = yr or y
        if nm and yr:
            idx[(nm, yr)].append((s, u))

    per_source = Counter()
    per_decade = Counter(); per_decade_tot = Counter()
    matched = {}
    for mid, title in movies:
        nm, yr = name_year(title)
        if not nm or not yr:
            continue
        per_decade_tot[(yr // 10) * 10] += 1
        hit = None
        if (nm, yr) in idx:
            hit = idx[(nm, yr)]
        else:
            # allow the source title to carry extra words ("... 2025 hindi dubbed")
            for (sn, sy), rows in idx.items():
                if sy != yr:
                    continue
                a_, b_ = set(nm.split()), set(sn.split())
                if b_ and len(a_ & b_) / len(b_) >= a.min_cover and len(a_ & b_) / len(a_) >= 0.8:
                    hit = rows
                    break
        if hit:
            matched[mid] = hit
            for s, _ in hit:
                per_source[s] += 1
            per_decade[(yr // 10) * 10] += 1

    tot = len(movies)
    print(f"catalogue films        : {tot}")
    print(f"matched by source index: {len(matched)}  ({100 * len(matched) / tot:.1f}%)")
    print(f"already have a link    : {len(have)}  ({100 * len(have) / tot:.1f}%)")
    print()
    print("films matcheable per source:")
    for s, n in per_source.most_common():
        print(f"  {s:14s} {n:6d}")
    if a.by_decade:
        print("\ncoverage by decade:")
        for d in sorted(per_decade_tot):
            n, t = per_decade.get(d, 0), per_decade_tot[d]
            print(f"  {d}s  {n:5d}/{t:<5d}  {100 * n / t:5.1f}%")


if __name__ == "__main__":
    main()
