# UHDMovies — working resolver (repro)

Verified 2026-12-12 from `https://uhdmovies.ceo` (live, in `domains.json`). Working code:
`scripts/uhdmovies.py`. Byte-verified: **matroska**, 3 MiB fetched of a 49.8 GB REMUX.

## 1. Hop sequence that worked

```
GET  https://uhdmovies.ceo/search/<query>                                  200  -> article links "download-*"
GET  https://uhdmovies.ceo/download-<slug>/                                200  -> maxbutton hrefs with ?sid=
GET  https://en.thenaukriadda.in/?sid=<b64>                                200  "Please wait...", <input name="_lp_http">
POST https://en.thenaukriadda.in/              _lp_http=<v>                200  decoy article page
GET  https://en.thenaukriadda.in/<random-slug>/ ...                        200  (only if POST 302s; manual)
POST https://en.thenaukriadda.in/<random-slug>/ _lp_http2,_lp_token,_lp_chain,_lp_hop_index   200  gate stage 2
GET  https://en.thenaukriadda.in/?lp_go=lp-<id>                            200  "Please wait..." + location.replace(...)
GET  https://driveseed.org/r?key=<b64>&id=<b64>                            200  437 B, window.location.replace("/file/<fid>")
GET  https://driveseed.org/file/<fid>                                      200  filename + size + buttons
GET  https://cdn.video-gen.xyz/<blob>::<sig>                               302  Location: https://video-seed.dev/?url=<enc>
GET  https://video-seed.dev/?url=<enc>                                     200  player shell; decoded url= IS the file
GET  https://video-downloads.googleusercontent.com/<blob>                  200  video/mkv, 1a45dfa3
```

Never more than 6 POST hops. Both `driveseed` and `video-gen` hops are **302 with
`Location`** — must be read by hand (a JS `location.replace` appears on some r2 paths).

## 2. Exact regexes / field names / cookies

```python
FORM       = r'<form[^>]*method="POST"[^>]*action="([^"]+)"[^>]*>(.*?)</form>'   # + re.S|re.I
HIDDEN     = r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"'
SET_COOKIE = r'(?:sc|s_343)\(\s*["\']([\w-]+)["\']\s*,\s*["\']([^"\']+)["\']'   # JS-set cookie
GO         = r'[?&](lp_go|go)=([\w-]+)'
REPLACE    = r'location\.replace\(\s*["\']([^"\']+)["\']'
LABELS     = "Cloud Download" (direct pub-*.r2.dev) | "Instant Download" (needs one hop)
```
Form field names seen, in order: `_lp_http` → `_lp_http2`,`_lp_token`,`_lp_chain`,`_lp_hop_index`.
A gate form is identified only by *some* hidden field starting with `_`.
Cookie names seen: `lp_ck_test` (HTTP `Set-Cookie`, set=1 then `deleted` on hop 1) and
the per-session `lp-<id>` (JS `sc(...)`, value needs `.replace("\\/", "/")`).
Accept an `<a href=...sid...>` only if a text node before it held `[ NN.NN GB ]`.

## 3. Final direct URL shape

```
https://video-downloads.googleusercontent.com/<blob>     200  video/mkv  matroska 1a45dfa3
(pub-<id>.r2.dev/<key>  when the button says "Cloud Download" — returns it directly)
```
Byte-verified with `Range: bytes=0-3145727`, `stream=True`, break at 3 MiB, `close()`:
`content-type: video/mkv`, `magic 1a45dfa3`, `bytes_read 3145728`, server reports
`content-length 53475222030` (49.8 GB). Range is **ignored** (200, no `Content-Range`) —
so you must break early or you pull the whole film.

## 4. What silently fails (each one breaks it, none raises an error)

- **A cookie jar.** The key cookie is set by JS; OkHttp/requests jars also overwrite a
  hand-written `Cookie` header. Use a plain dict, build `Cookie:` by hand, parse
  `Set-Cookie` + script `sc()` yourself, and keep `allow_redirects=False`.
- **A stale `?sid=`.** Replaying an sid captured earlier still walks every hop happily,
  then hop `?lp_go=` returns `200 "Session expired"` (1800 B). Always re-fetch the movie
  page for a fresh sid; treat "Session expired" as a hard error.
- **Link order.** Description/category links (`4K Movies`, `3D Movies`, `UHDMOVIES`) come
  before the real ones and also carry `?sid=`. Match by the `[ 22.02 GB ]` info line.
- **URL-decoding the `url=` param.** `video-seed.dev/?url=<enc>` must be `unquote`d, or you
  fetch the player shell HTML (`text/html`, magic `3c21444f`).

## 5. Working code (rough, but this exact flow produced the verified URL)

```python
import re, urllib.parse, html as H
from curl_cffi import requests as cffi
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
FORM = re.compile(r'<form[^>]*method="POST"[^>]*action="([^"]+)"[^>]*>(.*?)</form>', re.I|re.S)
HIDDEN = re.compile(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"')
SET_COOKIE = re.compile(r'''(?:sc|s_343)\(\s*["']([\w-]+)["']\s*,\s*["']([^"']+)["']''')
GO = re.compile(r'[?&](lp_go|go)=([\w-]+)')
REPLACE = re.compile(r'''location\.replace\(\s*["']([^"']+)["']''')

def req(m, url, cookies, referer=None, data=None):
    h = {"User-Agent": UA}
    if referer: h["Referer"] = referer
    if cookies: h["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    if data is not None:
        h["Content-Type"] = "application/x-www-form-urlencoded"
        h["Origin"] = re.match(r'(https?://[^/]+)', url).group(1)
    r = cffi.request(m, url, headers=h, data=data, timeout=40,
                     impersonate="chrome", allow_redirects=False)
    for bit in (r.headers.get("set-cookie") or "").split(","):          # manual jar
        first = bit.split(";")[0].strip()
        if "=" in first:
            k, _, v = first.partition("=")
            cookies.pop(k.strip(), None) if v.strip() == "deleted" else cookies.__setitem__(k.strip(), v.strip())
    return r

def gate(gate_url, referer="https://uhdmovies.ceo/"):
    cookies, page_url, hops = {}, gate_url, 0
    body = req("GET", gate_url, cookies, referer).text
    while hops < 6:
        for n, v in SET_COOKIE.findall(body):                 # JS cookie, by hand
            cookies[n] = v.replace("\\/", "/")
        g = GO.search(body)
        if g: break
        f = next((x for x in FORM.finditer(body)
                  if any(n.startswith("_") for n, _ in HIDDEN.findall(x.group(2)))), None)
        if not f: raise RuntimeError(f"no gate form at {page_url}")
        action = urllib.parse.urljoin(page_url, f.group(1))
        fields = {n: H.unescape(v) for n, v in HIDDEN.findall(f.group(2))}
        r = req("POST", action, cookies, page_url, fields); hops += 1
        if r.status_code in (301, 302, 303, 307, 308):         # manual redirect
            loc = urllib.parse.urljoin(action, r.headers["location"])
            r = req("GET", loc, cookies, action); action = loc
        body, page_url = r.text, action
    if not g: raise RuntimeError("no lp_go token")
    origin = re.match(r'(https?://[^/]+)', page_url).group(1)
    body = req("GET", f"{origin}/?{g.group(1)}={g.group(2)}", cookies, page_url).text
    if "session expired" in body.lower(): raise RuntimeError("Session expired = stale sid")
    return REPLACE.search(body).group(1).replace("\\/", "/")

def resolve(sid_url):
    url = gate(sid_url); cookies = {}
    for _ in range(4):                                          # driveseed /r -> /file/<fid>
        r = req("GET", url, cookies, referer="https://en.thenaukriadda.in/")
        m = REPLACE.search(r.text) or re.search(r'''window\.location(?:\.href)?\s*=\s*["']([^"']+)''', r.text)
        if not m: break
        url = urllib.parse.urljoin(url, m.group(1).replace("\\/", "/"))
    body = r.text
    name = (re.search(r'property="og:title" content="Download (.+?) - [\d.]+[KMG]B"', body) or [None,''])[1]
    a = re.search(r'<a[^>]*href="(https://[^"]+)"[^>]*>\s*(?:<[^>]+>\s*)*Instant Download', body)
    r2 = req("GET", H.unescape(a.group(1)), cookies, referer=url)
    loc = r2.headers.get("location") or r2.url
    direct = urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query).get("url", [loc])[0]
    return {"direct_url": direct, "filename": name}

def verify(url, n=3*1024*1024):
    r = cffi.get(url, headers={"User-Agent": UA, "Range": f"bytes=0-{n-1}"},
                 impersonate="chrome", stream=True, timeout=40)
    buf = b""
    try:
        for p in r.iter_content(65536):
            buf += p
            if len(buf) >= n: break
    finally:
        r.close()
    return buf[:4].hex(), r.headers.get("content-type"), len(buf)
```
