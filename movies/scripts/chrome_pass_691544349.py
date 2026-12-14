"""Single-shot genuine-Chrome attempt: pass the Cloudproxy challenge with an
un-automated Chrome (remote-debugging-port only, no --enable-automation), then read
the resulting page over CDP without touching the page during the challenge.

  .venv/bin/python scripts/chrome_pass_691544349.py <url> [--out stem] [--wait 25]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import time
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
PORT = 9411


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--out", default="pass")
    ap.add_argument("--wait", type=float, default=25.0)
    ap.add_argument("--profile", default="/tmp/prof691p")
    a = ap.parse_args()

    subprocess.run(["open", "-na", "Google Chrome", "--args",
                    f"--user-data-dir={a.profile}", f"--remote-debugging-port={PORT}",
                    "--no-first-run", "--no-default-browser-check",
                    "--window-size=1300,900", a.url], check=False)
    t0 = time.time()
    up = False
    while time.time() - t0 < 20:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2)
            up = True
            break
        except Exception:
            time.sleep(0.6)
    print("cdp_up:", up)
    if not up:
        return 2
    # let the (genuinely un-automated) page finish its challenge before we attach
    time.sleep(a.wait)

    from playwright.sync_api import sync_playwright

    reqs: list[dict] = []
    with sync_playwright() as pw:
        br = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        ctx = br.contexts[0]
        pages = [p for p in ctx.pages if "691544349" in (p.url or "")]
        pg = pages[0] if pages else (ctx.pages[0] if ctx.pages else ctx.new_page())
        pg.on("request", lambda r: reqs.append({"m": r.method, "u": r.url[:160]}))
        html, txt, title, final = "", "", "", ""
        try:
            title = pg.title()
        except Exception:
            pass
        try:
            final = pg.url
        except Exception:
            pass
        try:
            html = pg.content()
        except Exception as e:
            print("content:", type(e).__name__, str(e)[:100])
        try:
            txt = pg.inner_text("body")[:1500].replace("\n", " | ")
        except Exception:
            pass
        cookies = [{"name": c["name"], "value": c["value"][:24], "domain": c["domain"]}
                   for c in ctx.cookies()]
        out = REPO / "reports"
        (out / f"_{a.out}.html").write_text(html, encoding="utf-8")
        (out / f"_{a.out}.json").write_text(json.dumps(
            {"final": final, "title": title, "txt": txt, "cookies": cookies,
             "reqs": reqs}, indent=1), encoding="utf-8")
        print("TITLE:", title, "| FINAL:", final, "| len:", len(html))
        print("TEXT:", txt[:800])
        print("COOKIES:", cookies)
        print("REQS:")
        for r in reqs[:30]:
            print("  ", r["m"], r["u"])
        br.close()   # detaches CDP, leaves Chrome running
    return 0


if __name__ == "__main__":
    sys.exit(main())
