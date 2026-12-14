"""One-shot browser probe for https://691544349.xyz/ (challenge-protected).

Usage:
  .venv/bin/python scripts/probe_691544349.py [url] [--wait 20] [--out stem]

Dumps page HTML + every network request to reports/_<stem>.html / .json so the
tab can be closed quickly (the harness reaps tabs after ~25-30s).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
PW_ARGS = ["--no-sandbox", "--disable-dev-shm-usage",
           "--disable-blink-features=AutomationControlled", "--disable-gpu",
           "--no-first-run", "--no-default-browser-check"]
CHALLENGE = ("just a moment", "attention required", "checking your browser",
             "ddos-guard", "verifying you are human")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?", default="https://691544349.xyz/")
    ap.add_argument("--wait", type=float, default=20.0)
    ap.add_argument("--out", default="probe")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--profile", default="")
    a = ap.parse_args()

    from playwright.sync_api import sync_playwright

    reqs: list[dict] = []
    with sync_playwright() as pw:
        if a.profile:
            ctx = pw.chromium.launch_persistent_context(
                a.profile, headless=not a.headed, channel="chrome", args=PW_ARGS,
                viewport={"width": 1366, "height": 900}, locale="en-US")
            br = None
            pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        else:
            br = pw.chromium.launch(headless=not a.headed, channel="chrome", args=PW_ARGS)
            ctx = br.new_context(viewport={"width": 1366, "height": 900},
                                 user_agent=None, locale="en-US")
            pg = ctx.new_page()

        try:
            ctx.add_init_script("""
                Object.defineProperty(navigator,'webdriver',{get:()=>undefined});
                window.chrome = window.chrome || {runtime:{}};
                Object.defineProperty(navigator,'languages',{get:()=>['en-US','en']});
                Object.defineProperty(navigator,'plugins',{get:()=>[1,2,3,4,5]});
            """)
        except Exception:
            pass

        def on_req(r):
            try:
                reqs.append({"m": r.method, "url": r.url, "pd": (r.post_data or "")[:400],
                             "type": r.resource_type, "nav": r.is_navigation_request()})
            except Exception:
                pass

        def on_resp(r):
            try:
                for d in reqs:
                    if d["url"] == r.url and "status" not in d:
                        d["status"] = r.status
                        d["ct"] = (r.headers or {}).get("content-type", "")
                        break
            except Exception:
                pass

        pg.on("request", on_req)
        pg.on("response", on_resp)
        t0 = time.time()
        try:
            pg.goto(a.url, wait_until="domcontentloaded", timeout=30000)
        except Exception as e:
            print("goto:", type(e).__name__, str(e)[:120], file=sys.stderr)
        title = ""
        while time.time() - t0 < a.wait:
            try:
                title = (pg.title() or "")
            except Exception:
                break
            if title and not any(c in title.lower() for c in CHALLENGE):
                break
            time.sleep(0.7)
        html = ""
        try:
            html = pg.content()
        except Exception as e:
            print("content:", type(e).__name__, str(e)[:120], file=sys.stderr)
        try:
            txt = pg.inner_text("body")[:600].replace("\n", " | ")
        except Exception:
            txt = ""
        try:
            pg.screenshot(path=str(REPO / "reports" / f"_{a.out}.png"))
        except Exception:
            pass
        final_url = ""
        try:
            final_url = pg.url
        except Exception:
            pass
        try:
            ctx.close()
        except Exception:
            pass
        try:
            br.close()
        except Exception:
            pass

    out = REPO / "reports"
    out.mkdir(exist_ok=True)
    (out / f"_{a.out}.html").write_text(html or "", encoding="utf-8")
    (out / f"_{a.out}.json").write_text(json.dumps(
        {"final_url": final_url, "title": title, "elapsed": round(time.time() - t0, 1),
         "requests": reqs}, indent=1), encoding="utf-8")
    print("body_text:", txt)
    print(f"final_url={final_url}\ntitle={title!r}\nhtml={len(html)}B "
          f"requests={len(reqs)} -> reports/_{a.out}.html/.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
