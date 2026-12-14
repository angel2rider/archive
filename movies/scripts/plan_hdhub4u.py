#!/usr/bin/env python3
"""hdhub4u bulk pass: 3,245 catalogue films it indexes, resolved through the easy path.

Its detail pages hand back nested {options:[{label,size_bytes,links:[{url}]}]}; the link
302s to .../dl.php?link=<google url>, and that parameter is the file. No cipher, no gate.
"""
import argparse, json, re, sqlite3, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import coverage as cov, multisource as ms, site_hdhub4u as hd
DB = Path(__file__).resolve().parent.parent / "queue.db"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    c = sqlite3.connect(DB)
    have = {r[0] for r in c.execute("SELECT DISTINCT movie_id FROM releases WHERE state='resolved'")}
    claim = set()
    for t, u in c.execute("SELECT title,url FROM src_catalogue WHERE source='hdhub4u'"):
        nm, yr = cov.name_year(t or "")
        if nm and yr:
            claim.add((nm, yr))
    todo = [(m, t) for m, t in c.execute("SELECT id,title FROM movies")
            if m not in have and cov.name_year(t) in claim]
    c.close()
    todo = todo[:a.limit]
    print(f"hdhub4u-claimable unresolved: {len(todo)}", flush=True)

    def one(item):
        mid, title = item
        m = re.match(r"^(.*?)\s*\((\d{4})\)", title)
        if not m:
            return mid, title, []
        try:
            raw = hd.resolve(f"{m.group(1)} {m.group(2)}", do_verify=False)
            fin = ms.unwrap_rich(raw, "hdhub4u", go_final=True)
        except Exception:
            return mid, title, []
        return mid, title, fin or []

    hit = rows = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for i, (mid, title, fin) in enumerate(ex.map(one, todo), 1):
            if fin:
                hit += 1
                rows += ms.save(fin, mid, "")
                print(f"  [{i}] {title[:34]:36s} {len(fin)} links ({time.time()-t0:.0f}s)", flush=True)
            elif i % 25 == 0:
                print(f"  [{i}/{len(todo)}] {hit} films, {rows} rows, {time.time()-t0:.0f}s", flush=True)
    print(json.dumps({"tried": len(todo), "films_with_links": hit, "rows": rows,
                      "rate": round(100 * hit / max(1, len(todo)), 1),
                      "seconds": round(time.time() - t0)}))


if __name__ == "__main__":
    main()
