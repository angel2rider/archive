#!/usr/bin/env python3
"""
match_probe.py - "catalogue -> bytes" matcher.

Given a catalogue record (title, year, wanted resolution), ask public metadata
endpoints what releases exist and score them. The whole point is the *false
positive* rate: a wrong film downloaded is worse than no download, so every
candidate has to survive hard guards before it may be called a match.

Sources (no API keys):
  yts.rs              structured title/year/torrents, clean, good for 2010+ films
  api.knaben.org      multi-tracker aggregator: title, magnet, seeders, bytes
  apibay.org          The Pirate Bay mirror; shallow index, strong on older titles

Usage:
    python3 scripts/match_probe.py --titles "28 Years Later|2025" "Twisters|2024"
    python3 scripts/match_probe.py --db /tmp/cat4.db --limit 8 --json /tmp/mp.json
    python3 scripts/match_probe.py --list          # built-in diverse sample

Exit code 0 always (this is a probe, not a gate).
"""

from __future__ import annotations

import argparse
import difflib
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36")

# --------------------------------------------------------------------------- #
# text normalisation
# --------------------------------------------------------------------------- #
LEADING_ARTICLES = ("the ", "a ", "an ")

# tokens that describe the encode, not the film
NOISE = {
    "1080p", "720p", "2160p", "480p", "4k", "uhd", "hdr", "hdr10", "dv", "dolby",
    "bluray", "blu", "ray", "brrip", "bdrip", "webrip", "web", "webdl", "web-dl",
    "hdtv", "dvdrip", "dvd", "remux", "x264", "x265", "h264", "h265", "hevc", "av1",
    "aac", "aac2", "ac3", "eac3", "dts", "dtshd", "truehd", "ddp", "dd", "atmos",
    "5", "1", "7", "2", "0", "hq", "proper", "repack", "extended", "unrated",
    "remastered", "imax", "internal", "dual", "audio", "subs", "sub", "multi",
    "yify", "yts", "rarbg", "galaxyrg", "evo", "fgt", "ntb", "cmrg", "flux",
    "hindi", "english", "dubbed", "esub", "vostfr", "truefrench", "nf", "amzn",
    "dsnp", "hmax", "atvp", "complete", "retail", "custom", "mkv", "mp4",
    "10bit", "8bit", "10bits", "hi10p", "ddp5", "dd5", "ddp2", "ds4k", "hdrip",
    "hin", "tel", "tam", "tamil", "telugu", "hq", "cam", "ts", "tc", "scr",
}

ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7,
         "viii": 8, "ix": 9, "x": 10}
WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "seven": 7, "eight": 8, "nine": 9, "ten": 10}

YEAR_RE = re.compile(r"(19\d{2}|20\d{2})")
RES_RE = re.compile(r"\b(2160p|1080p|720p|480p|4k)\b", re.I)


def norm(s: str) -> str:
    """Aggressive title normalisation: punctuation, articles, case."""
    s = html.unescape(s or "").lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[\u2018\u2019\u201c\u201d'`\u00b4]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for a in LEADING_ARTICLES:
        if s.startswith(a):
            s = s[len(a):]
            break
    return s.strip()


def norm_strict(s: str) -> str:
    """Like norm() but keeps leading articles: 'The Twisters' must not look
    identical to 'Twisters' -- mockbusters lean on exactly that trick."""
    s = html.unescape(s or "").lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[\u2018\u2019\u201c\u201d'`\u00b4]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def strip_year(title: str):
    """'Nosferatu (2024)' -> ('Nosferatu', 2024)

    Parenthesised years win, because some films are *named* after a year
    ('1917', '2073', '2012'): stripping the leading token would erase the title.
    """
    raw = title or ""
    m = re.search(r"[(\[]((?:19|20)\d{2})[)\]]", raw)
    if not m:
        # a year token that is not the first title word, e.g. 'Nosferatu.2024.1080p'
        for cand in re.finditer(r"(?<![\d])((?:19|20)\d{2})(?![\d])", raw):
            if raw[:cand.start()].strip(" ._-[]()"):
                m = cand
                break
    if not m:
        return raw.strip(" ._-"), None
    year = int(m.group(1))
    t = raw[:m.start()] + " " + raw[m.end():]
    t = re.sub(r"[()\[\]{}]", " ", t)
    return re.sub(r"\s+", " ", t).strip(" -_."), year


def clean_title(s: str) -> str:
    """Drop encode noise so 'Twisters 1080p WEBRip 5.1 x264-NTb' compares as
    'Twisters'. Without this, every scene release looks like a different film."""
    s = re.sub(r"[\[({][^\])}]*[\])}]", " ", s or "")
    # '-OFT', '-LAMA', '-NTb' style release groups: everything after the tag
    s = re.split(r"[-–]\s*[A-Za-z0-9]+\s*$", s)[0]
    toks = [t for t in re.split(r"[^A-Za-z0-9]+", s) if t]
    kept = [t for t in toks if t.lower() not in NOISE]
    # a year-looking token is noise only when something else is left:
    # "1917", "2073", "2012" are film titles, not release years
    if len(kept) > 1:
        kept = [t for t in kept if not re.fullmatch(r"(19|20)\d{2}", t)]
    return " ".join(kept)


def title_tokens(title: str) -> list[str]:
    return [t for t in norm(title).split() if t]


def significant_tokens(title: str) -> set[str]:
    """Title words only, with encode noise removed - used for subtitle guards."""
    return {t for t in title_tokens(title) if t not in NOISE and not t.isdigit()}


def installment_markers(title: str) -> set[str]:
    """Numbers that mean 'this is a sequel': digits, roman numerals, number words."""
    toks = title_tokens(title)
    out = set()
    for i, t in enumerate(toks):
        if t.isdigit() and len(t) == 4 and 1900 <= int(t) <= 2099:
            continue  # that's a year, not a sequel number
        if t.isdigit() and t not in NOISE:
            out.add(t)
        elif t in ROMAN and i > 0:
            out.add(str(ROMAN[t]))
        elif t in WORDNUM and i > 0:
            out.add(str(WORDNUM[t]))
    return out


def resolution_of(text: str) -> str | None:
    m = RES_RE.search(text or "")
    if not m:
        return None
    r = m.group(1).lower()
    return "2160p" if r == "4k" else r


RES_ORDER = {"480p": 0, "720p": 1, "1080p": 2, "2160p": 3}


def human(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.1f} {u}"
        n /= 1024.0


# --------------------------------------------------------------------------- #
# sources
# --------------------------------------------------------------------------- #
def _get(url, timeout=25, data=None, headers=None):
    h = {"User-Agent": UA, "Accept": "application/json,*/*"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    if raw[:1] not in (b"[", b"{"):
        raise ValueError("not json")
    return json.loads(raw)


def src_yts(query, wanted_res):
    """YTS: structured year + per-quality torrents."""
    url = ("https://yts.rs/api/v2/list_movies.json?limit=8&query_term="
           + urllib.parse.quote(query))
    d = _get(url)
    out = []
    for m in (d.get("data") or {}).get("movies") or []:
        title = m.get("title_long") or m.get("title") or ""
        tname, _ = strip_year(title)
        for t in m.get("torrents") or []:
            out.append({
                "source": "yts",
                "imdb": m.get("imdb_code"),
                "title": tname,
                "year": int(m["year"]) if str(m.get("year", "")).isdigit() else None,
                "resolution": t.get("quality"),
                "size": int(t.get("size_bytes") or 0) or None,
                "seeders": t.get("seeds"),
                "url": f"magnet:?xt=urn:btih:{t.get('hash')}"
                       f"&dn={urllib.parse.quote(tname)}",
                "raw": title,
            })
    return out


def src_knaben(query, wanted_res):
    """Knaben: multi-tracker, real seeder counts, magnet per release."""
    payload = json.dumps({"query": query, "size": 30,
                          "categories": [2000000, 3000000]}).encode()
    d = _get("https://api.knaben.org/v1", data=payload,
             headers={"Content-Type": "application/json"})
    out = []
    for h in d.get("hits") or []:
        title = h.get("title") or ""
        tname, year = strip_year(title)
        out.append({
            "source": "knaben",
            "title": tname,
            "year": year,
            "resolution": resolution_of(title),
            "size": h.get("bytes"),
            "seeders": h.get("seeders"),
            "url": h.get("magnetUrl"),
            "raw": title,
        })
    return out


def src_apibay(query, wanted_res):
    """The Pirate Bay mirror: no year field, parse it out of the name."""
    url = f"https://apibay.org/q.php?q={urllib.parse.quote(query)}&cat=200"
    d = _get(url)
    out = []
    for h in d if isinstance(d, list) else []:
        if h.get("id") == "0":
            continue
        title = h.get("name") or ""
        tname, year = strip_year(title)
        out.append({
            "source": "apibay",
            "title": tname,
            "year": year,
            "resolution": resolution_of(title),
            "size": int(h.get("size") or 0) or None,
            "seeders": int(h.get("seeders") or 0),
            "url": f"magnet:?xt=urn:btih:{h.get('info_hash')}&dn={urllib.parse.quote(title)}",
            "raw": title,
        })
    return out


def _cinemeta(path):
    return _get("https://v3-cinemeta.strem.io/" + path, timeout=20)


def canonical_id(title, year):
    """IMDb id for the *wanted* film, from Cinemeta's search. Used as an
    independent identity check: a torrent whose imdb id disagrees is a
    different film no matter how similar the name looks."""
    q = urllib.parse.quote(title)
    try:
        d = _cinemeta(f"catalog/movie/top/search={q}.json")
    except Exception:
        return None
    for m in (d.get("metas") or [])[:25]:
        name = (m.get("name") or "").strip()
        ry = (m.get("releaseInfo") or "")[:4]
        if norm(name) == norm(title) and (not year or ry == str(year)):
            return m.get("imdb_id")
    return None


def canonical_meta(imdb_id):
    try:
        d = _cinemeta(f"meta/movie/{imdb_id}.json")
    except Exception:
        return None
    m = d.get("meta") or {}
    if not m:
        return None
    ry = str(m.get("year") or (m.get("releaseInfo") or ""))[:4]
    return {"name": m.get("name"), "year": int(ry) if ry.isdigit() else None}


SOURCES = (("yts", src_yts), ("knaben", src_knaben), ("apibay", src_apibay))


# --------------------------------------------------------------------------- #
# scoring
# --------------------------------------------------------------------------- #
def score_candidate(want, cand):
    """Returns (score, verdict, reasons). verdict in {'reject','weak','confident'}.

    Hard guards run first and can only reject. Soft signals add score.
    """
    wn, wy = norm(clean_title(want["title"])), want["year"]
    cn, cy = norm(clean_title(cand["title"])), cand["year"]
    reasons = []

    # G1 - year window. A remake/sequel trap is almost always a year gap.
    if wy and cy:
        dy = abs(wy - cy)
        if dy >= 2:
            return 0, "reject", [f"year {cy} vs {wy} (off by {dy})"]
    elif wy and not cy:
        reasons.append("candidate year unknown")

    # G1b - identity: if both sides carry an IMDb id they must agree, and a
    # candidate with an id we can resolve must resolve to the same film.
    want_imdb = want.get("imdb")
    cand_imdb = cand.get("imdb")
    if want_imdb and cand_imdb and want_imdb != cand_imdb:
        return 0, "reject", [f"imdb {cand_imdb} != {want_imdb}"]
    if cand_imdb and (want_imdb or True):
        meta = canonical_meta(cand_imdb)
        if meta and meta.get("name"):
            if norm(meta["name"]) != wn:
                return 0, "reject", [f"{cand_imdb} is {meta['name']!r}"]
            if wy and meta.get("year") and abs(meta["year"] - wy) >= 2:
                return 0, "reject", [f"{cand_imdb} is {meta.get('year')}"]

    # G1c - article-strict title: 'The Twisters' is not 'Twisters'
    strict_same = norm_strict(want["title"]) == norm_strict(cand["title"])
    article_trap = (not strict_same) and (wn == cn)

    # G2 - installment markers: 'Inside Out' must not match 'Inside Out 2',
    # and '28 Years Later' must not match '... The Bone Temple'.
    wm, cm = installment_markers(want["title"]), installment_markers(cand["title"])
    if cm - wm:
        return 0, "reject", [f"extra installment markers {sorted(cm - wm)}"]
    if wm - cm:
        return 0, "reject", [f"missing installment markers {sorted(wm - cm)}"]

    # G3 - subtitle superset: candidate carries extra story words.
    wset, cset = significant_tokens(want["title"]), significant_tokens(cand["title"])
    extra = cset - wset
    missing = wset - cset
    subtitle_penalty = 0
    if extra and not missing:
        subtitle_penalty = 18
        reasons.append(f"candidate has extra title words {sorted(extra)[:3]}")
    if missing:
        subtitle_penalty = max(subtitle_penalty, 25)
        reasons.append(f"candidate missing title words {sorted(missing)[:3]}")

    # G4 - resolution: never accept below what the catalogue asked for
    want_res = RES_ORDER.get(want.get("resolution") or "1080p", 2)
    cand_res = RES_ORDER.get(cand.get("resolution") or "", -1)
    if cand_res < 0:
        reasons.append("resolution unknown")
    elif cand_res < want_res:
        return 0, "reject", [f"{cand['resolution']} below wanted {want.get('resolution')}"]

    # --- soft scoring ---------------------------------------------------- #
    ratio = difflib.SequenceMatcher(None, wn, cn).ratio()
    exact = wn == cn
    title_pts = 55.0 if exact else 55.0 * (ratio ** 2)
    year_pts = 25.0 if (wy and cy and wy == cy) else (12.0 if (wy and cy) else 0.0)

    if cand_res >= 0:
        res_pts = 10.0 if cand_res == want_res else 8.0
    else:
        res_pts = 2.0

    seeds = cand.get("seeders")
    if isinstance(seeds, (int, float)) and seeds > 0:
        import math
        seed_pts = min(10.0, 10.0 * math.log10(1 + seeds) / 3.0)  # 1000 seeds -> 10
    else:
        seed_pts = 0.0

    # G6 - size sanity: a 1080p feature under ~700 MB is usually a sample or
    # a mislabelled episode; over 60 GB is a season pack.
    size = cand.get("size") or 0
    size_penalty = 0
    if size:
        gb = size / (1024 ** 3)
        if gb < 0.7:
            size_penalty = 30
            reasons.append(f"size {human(size)} too small to be a feature")
        elif gb > 60:
            size_penalty = 30
            reasons.append(f"size {human(size)} too large (pack?)")

    if article_trap:
        subtitle_penalty = max(subtitle_penalty, 20)
        reasons.append("differs by leading article (mockbuster pattern)")

    score = title_pts + year_pts + res_pts + seed_pts - subtitle_penalty - size_penalty

    confident = (
        exact
        and strict_same
        and not article_trap
        and wy is not None and cy is not None and wy == cy
        and cand_res >= want_res
        and (seeds or 0) >= 5
        and size_penalty == 0
        and subtitle_penalty == 0
        and score >= 85
    )
    if confident:
        verdict = "confident"
    elif score >= 60 and size_penalty == 0:
        verdict = "weak"
    else:
        verdict = "reject"
        if not reasons:
            reasons.append(f"score {round(score,1)} < 60 (title similarity {round(ratio,2)})")
    return round(score, 1), verdict, reasons


def probe_title(want, verbose=True):
    """Query every source, score everything, return the best plus the rejects."""
    want["imdb"] = canonical_id(want["title"], want.get("year"))
    if verbose:
        print(f"    canonical id: {want['imdb'] or 'not found'}", file=sys.stderr)
    cands = []
    errors = []
    queries = [f"{want['title']} {want['year']}" if want.get("year") else want["title"],
               want["title"]]
    seen = set()
    for source_name, fn in SOURCES:
        got = 0
        for q in queries[:2]:
            try:
                for c in fn(q, want.get("resolution")):
                    key = (c["source"], (c.get("url") or "")[:80])
                    if key in seen:
                        continue
                    seen.add(key)
                    cands.append(c)
                    got += 1
            except (urllib.error.URLError, ValueError, TimeoutError, OSError) as e:
                errors.append(f"{source_name}: {type(e).__name__}")
                break
        if verbose:
            print(f"    {source_name:8s} {got:3d} raw candidates", file=sys.stderr)

    scored = []
    for c in cands:
        s, v, why = score_candidate(want, c)
        scored.append({**c, "score": s, "verdict": v, "reasons": why})
    scored.sort(key=lambda c: (-c["score"], -(c.get("seeders") or 0)))

    best = scored[0] if scored else None
    rejects = [c for c in scored if c["verdict"] == "reject"]
    return {
        "want": want,
        "best": best,
        "top": scored[:5],
        "rejects": rejects[:6],
        "n_candidates": len(cands),
        "errors": errors,
        "verdict": best["verdict"] if best else "none",
    }


SAMPLE = [
    ("28 Years Later", 2025, "1080p"),
    ("12th Fail", 2023, "1080p"),
    ("65", 2023, "1080p"),
    ("2073", 2024, "1080p"),
    ("10 Lives", 2024, "1080p"),
    ("Nosferatu", 2024, "1080p"),
    ("Twisters", 2024, "1080p"),
    ("#Cult", 2026, "1080p"),
]


def load_from_db(path, limit):
    import sqlite3
    con = sqlite3.connect(path)
    rows = con.execute(
        "SELECT name, year FROM titles WHERE year BETWEEN 2023 AND 2026 "
        "ORDER BY name LIMIT ?", (limit,)).fetchall()
    con.close()
    out = []
    for name, year in rows:
        t, _y = strip_year(name)
        out.append((t, year, "1080p"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--titles", nargs="*", help='"Title|Year" pairs')
    ap.add_argument("--db", help="catalogue sqlite to sample titles from")
    ap.add_argument("--limit", type=int, default=8)
    ap.add_argument("--json", help="write full results here")
    ap.add_argument("--list", action="store_true", help="use the built-in sample")
    a = ap.parse_args()

    if a.titles:
        wants = []
        for raw in a.titles:
            parts = raw.split("|")
            wants.append((parts[0], int(parts[1]) if len(parts) > 1 and parts[1] else None,
                          parts[2] if len(parts) > 2 else "1080p"))
    elif a.db:
        wants = load_from_db(a.db, a.limit)
    else:
        wants = SAMPLE

    results = []
    for title, year, res in wants:
        want = {"title": title, "year": year, "resolution": res}
        print(f"\n=== {title} ({year}) @ {res} ===", file=sys.stderr)
        r = probe_title(want)
        results.append(r)
        b = r["best"]
        if b:
            print(f"  -> {r['verdict'].upper():9s} {b['score']:5.1f}  {b['title']} "
                  f"[{b['resolution']}] {human(b.get('size'))} seeds={b.get('seeders')} "
                  f"({b['source']})", file=sys.stderr)
        else:
            print("  -> NONE", file=sys.stderr)

    print("\n" + "=" * 100)
    print(f"{'catalogue title':38s} {'year':5s} {'verdict':10s} {'score':6s} matched candidate")
    print("-" * 100)
    for r in results:
        w = r["want"]
        b = r["best"]
        name = (b["title"][:42] if b else "-")
        print(f"{w['title'][:38]:38s} {str(w['year']):5s} {r['verdict']:10s} "
              f"{(b['score'] if b else 0):6} {name}")

    counts = {"confident": 0, "weak": 0, "none": 0}
    for r in results:
        counts[r["verdict"] if r["verdict"] in counts else "none"] += 1
    print("-" * 100)
    print(f"confident={counts['confident']}  weak={counts['weak']}  none={counts['none']}")

    if a.json:
        with open(a.json, "w") as f:
            json.dump(results, f, indent=2)
        print(f"\njson: {a.json}")


if __name__ == "__main__":
    main()
