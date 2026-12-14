"""Fetch pages from 691544349.xyz through the genuine Chrome that already holds
cp_clearance, over CDP (attach AFTER the challenge has been solved).

  .venv/bin/python scripts/cdp_fetch_691544349.py <url> [<url> ...] --out stem
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
PORT = 9411


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--out", default="page")
    ap.add_argument("--wait", type=float, default=6.0)
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()

    from playwright.sync_api import sync_playwright

    out = REPO / "reports"
    res = []
    with sync_playwright() as pw:
        br = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{a.port}")
        ctx = br.contexts[0]
        for i, u in enumerate(a.urls):
            reqs: list[dict] = []
            pg = ctx.new_page()
            pg.on("request", lambda r: reqs.append({"m": r.method, "u": r.url[:180]}))
            try:
                r = pg.goto(u, wait_until="domcontentloaded", timeout=40000)
                code = r.status if r else None
            except Exception as e:
                code, r = None, None
                print(f"[{i}] goto err {type(e).__name__} {str(e)[:90]}")
            time.sleep(a.wait)
            try:
                html = pg.content()
            except Exception:
                html = ""
            title = ""
            try:
                title = pg.title()
            except Exception:
                pass
            stem = f"_{a.out}{i}"
            (out / f"{stem}.html").write_text(html, encoding="utf-8")
            (out / f"{stem}.json").write_text(json.dumps(
                {"url": u, "title": title, "status": code, "bytes": len(html),
                 "reqs": reqs}, indent=1), encoding="utf-8")
            print(f"[{i}] {code} {len(html):7d}B title={title[:60]!r} {u}")
            api = [q["u"] for q in reqs if any(k in q["u"] for k in
                   ("api.", "/api", "tmdb", "tenrai", "graphql"))]
            for x in api[:12]:
                print("     api:", x)
            try:
                pg.close()
            except Exception:
                pass
            res.append({"url": u, "title": title, "status": code, "bytes": len(html)})
        br.close()
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
