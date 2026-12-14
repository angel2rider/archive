"""Second-stage probe: defeat Cloudproxy.lt challenge (cloudproxy.lt) enough to read
the page. Patches the known detector (console arg serialization via CDP Runtime) and
logs the encrypted reply POST.

  .venv/bin/python scripts/probe2_691544349.py <url> [--wait 22] [--out stem]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
import os
PW_ARGS = os.environ.get("PWARGS","").split() if os.environ.get("PWARGS") else []

STEALTH = r"""
(() => {
  // capture the plaintext env blob the challenge is about to encrypt
  try {
    const js = JSON.stringify;
    JSON.stringify = function (v, ...rest) {
      try { if (v && v.v === 'cp1') window.__cpenv = js.call(JSON, v); } catch(e){}
      return js.call(JSON, v, ...rest);
    };
  } catch(e){}
  try { window.chrome = window.chrome || {runtime: {}, app: {isInstalled: false}, csi: () => {}, loadTimes: () => {}}; } catch(e){}
  // The challenge reads an Error.stack getter through console.debug(); with the CDP
  // Runtime domain on, the argument gets serialized. Sanitize every console arg.
  try {
    const wrap = (n) => {
      const orig = console[n] ? console[n].bind(console) : function(){};
      console[n] = function(...a){
        return orig.apply(null, a.map(x => {
          if (x instanceof Error) return {message: String(x.message), stack: ''};
          try { if (x && typeof x === 'object' && 'stack' in x) return {str: String(x)}; } catch(e){}
          return x;
        }));
      };
    };
    ['debug','log','info','warn','error','trace','dir'].forEach(wrap);
  } catch(e){}
  try { Object.defineProperty(navigator, 'languages', {get: () => ['en-US','en']}); } catch(e){}
  try { Object.defineProperty(navigator, 'hardwareConcurrency', {get: () => 8}); } catch(e){}
})();
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--wait", type=float, default=22.0)
    ap.add_argument("--out", default="probe2")
    ap.add_argument("--headed", action="store_true", default=True)
    a = ap.parse_args()

    from playwright.sync_api import sync_playwright

    reqs: list[dict] = []
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=False, channel="chrome", args=PW_ARGS)
        ctx = br.new_context(viewport={"width": 1366, "height": 900}, locale="en-US")
        ctx.add_init_script(STEALTH)
        pg = ctx.new_page()

        def on_req(r):
            try:
                reqs.append({"m": r.method, "url": r.url, "pd": (r.post_data or "")[:300]})
            except Exception:
                pass

        def on_resp(r):
            try:
                for d in reqs:
                    if d["url"] == r.url and "status" not in d:
                        d["status"] = r.status
                        d["cp"] = (r.headers or {}).get("cp-mitigated", "")
            except Exception:
                pass

        pg.on("request", on_req)
        pg.on("response", on_resp)
        t0 = time.time()
        try:
            pg.goto(a.url, wait_until="domcontentloaded", timeout=30000)
        except Exception as e:
            print("goto:", type(e).__name__, str(e)[:100], file=sys.stderr)

        title = ""
        while time.time() - t0 < a.wait:
            try:
                title = pg.title() or ""
            except Exception:
                time.sleep(0.4)
                continue
            if "just a moment" not in title.lower() and title:
                break
            time.sleep(0.8)
        time.sleep(1.5)
        try:
            html = pg.content()
        except Exception:
            html = ""
        try:
            env = pg.evaluate("window.__cpenv || ''") or ""
        except Exception:
            env = ""
        try:
            txt = pg.inner_text("body")[:200].replace("\n", " | ")
        except Exception:
            txt = ""
        final = ""
        try:
            final = pg.url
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
    (out / f"_{a.out}.html").write_text(html, encoding="utf-8")
    (out / f"_{a.out}.json").write_text(json.dumps(
        {"final": final, "title": title, "reqs": reqs}, indent=1), encoding="utf-8")
    if env:
        try:
            d = json.loads(env)
            d.pop("cv", None)
            print("ENV:", json.dumps(d)[:1500])
        except Exception:
            print("ENVRAW:", env[:800])
    print("title:", title, "\nfinal:", final, "\ntext:", txt,
          "\nhtml:", len(html), "reqs:", len(reqs))
    for r in reqs[:15]:
        print(" ", r.get("status", "-"), r["m"], r["url"][:100], ("pd=" + r["pd"][:60]) if r.get("pd") else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
