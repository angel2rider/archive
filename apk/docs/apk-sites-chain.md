# apkvision.org / liteapks.com / modyolo.com — direct APK chains

**Status: shipped** as `apk/scripts/apkdl.py` (curl_cffi + stdlib, headless).

| site | search | post | direct link | HEAD |
|---|---|---|---|---|
| apkvision.org | yes (/?s=) | yes | yes, static | **200, 159.6 MB** |
| liteapks.com | listings only | yes | yes, base64 | **200, 159.4 MB** (token+referer) |
| modyolo.com | yes (www /?s=) | yes | yes, static | **200, 64.9 MB** (with clearance) |

Verified 2026-12-14. Two of the three do **not** behave the same on every
hostname of the domain, and that is the single most useful fact here.

---

## 1. apkvision.org — works completely, no browser, no cookies

    GET  /?s=<q>                          200
        <a class="apk-browse-card" href="https://apkvision.org/app/spotify-lite-30688/">
          <span class="apk-browse-card__title">Spotify Lite</span>
          <span class="apk-browse-card__version">v1.9.0.49155</span>

    GET  /app/<category>/<slug>-<id>/     200
        <title>Name APK Download v<ver> free</title>
        one /app/<cat>/<slug>-<id>/download/<tag>/ per variant

    GET  .../download/<tag>/              200
        page shows "Just a moment / Getting your link ready",
        data-download-seconds="7", a progress bar — COSMETIC.
        The real anchor is in the same HTML, inside <div class="download-ready">:
            <a class="fdl-btn downad"
               href="https://dl.apkvision.org/<slug>/<file>.apk">

    HEAD dl.apkvision.org/...             200  application/octet-stream
                                          accept-ranges: bytes

Same pattern as an1.com's countdown: the file never depends on waiting, only on
reading the right node. Measured: ReVanced `v20.14.43-apk` → 159,614,000 B
(159.6 MB, matches the page label) at ~2.7 MB/s.

**Gotcha:** not every post has variants. The Spotify post
(`/app/media-video/spotify-music-12044/`) has zero `/download/` anchors — the
app is listed but no file is linked. That is upstream, not a parse bug.

## 2. liteapks.com — works (token + referer)

Catalogue pages need Chrome's TLS fingerprint; urllib is rejected outright, so
the tool uses `curl_cffi` `impersonate="chrome"`.

| path | result |
|---|---|
| `/<slug>.html` | 200 |
| `/apps`, `/games` | 200 |
| `/?s=<q>` | **403 Cloudflare** (search scans the listings instead) |

    GET  /<slug>.html                     200
        href="https://liteapks.com/download/<slug>-<id>"
    GET  /download/<slug>-<id>/<n>        200   (mirror tabs /1 /2 /3)
        <div data-post-id="98" data-file-index="1"
             data-link="aHR0cHM6Ly9kb3dubG9hZC5saXRlYXBrcy5kZXYv..."
             data-dl="aHR0cHM6Ly9kbC5vcGVubW9kcy5vcmcvZ28v...">

Two parallel buttons live on that page. Both are base64, not redirects:

- `data-link` → the site's own CDN file:
  `https://download.liteapks.dev/Spotify/Spotify v9.2.8.2987 (Premium).apk`
- `data-dl` → an openmods affiliate chain (only some apps are enrolled):
  `https://dl.openmods.org/go/<id>/1` → JSON `{"hit":1,"go":...}` → 302s → file

**The .dev edge demands both guards that `site.js` adds** (found by reading the
download dispatch handler):

    token = btoa(btoa(String(now + 3*3600)))     // double-base64 expiry
    href  = data-link + "?token=" + token      // encodeURIComponent'd
    request Referer must be a liteapks.com URL  // the mirror page itself

Measured matrix (curl_cffi chrome impersonation):

| request | result |
|---|---|
| direct, no token | 403 `Access is not allowed.` |
| direct + token, no referer | 403 |
| direct + token, `Referer: <mirror page>` | **206, real file** |
| openmods chain, referer pinned to liteapks | **206** |
| openmods chain, referer = openmods URL | 403 |

Verified end to end (all `PK\x03\x04`, resumable):

    Spotify        v9.2.8.2987   167,144,473 B   (159.4 MB)
    TikTok         v48.0.9 arm8  227,018,459 B   (216.5 MB)
    YouTube ReVanced v21.47.483  150,823,815 B   (143.8 MB)
    TikTok via openmods fallback 392,038,505 B   (v47.8.3 -- older build!)

So direct is primary and openmods is fallback only: the affiliate chain serves
a *different* build (older TikTok, a campaign Spotify), which is exactly why
the tool labels it `(openmods affiliate)`. Not every post enrolls in data-dl —
YouTube ReVanced and CapCut have `data-link` only. Tokens are minted fresh at
resolve time (3-hour expiry; never cache the URL).

Earlier conclusion that this CDN was unreachable was wrong: it was missing the
token, and the hop-by-hop referer updates in the probe code broke the one
header the edge actually checks. A human click in a real browser succeeded the
whole time, which is how the discrepancy surfaced.

## 3. modyolo.com — site works on www, only the file host is walled

**The apex is challenged; `www.` is not.** This is the whole trick:

    https://modyolo.com/           403 "Just a moment..."
    https://www.modyolo.com/       200  165 KB, no challenge
    https://files-3.modyolo.com/   403 "Performing security verification"

So every page is fetched with `www.` pinned, and apex URLs found in the HTML
(they appear as `http://modyolo.com/<slug>.html` — note plain http) are
rewritten to `https://www.modyolo.com/...` before use.

    GET  /?s=<q>                          200
        <a class="... archive-post"
           href="http://modyolo.com/spotify-x-gold.html"
           title="Spotify X Gold">
    GET  /<slug>.html                     200
        <title>Spotify Premium v9.1.60.1970 MOD APK (...) Download</title>
    GET  /download/<slug>-<id>            200
        one <a href="https://files-<n>.modyolo.com/..."> per file:
          "Download apk"  110 MB  .xapk
          "Download xapk"  85M    .apk

**The file host** (`files-2` and `files-3`) serves Cloudflare's *non-interactive*
"Performing security verification" page on every path, including `/`. Measured
failure across every automated path:

- `curl_cffi` chrome / chrome131 / safari → 403
- headless real Chrome + `--disable-blink-features=AutomationControlled` +
  `navigator.webdriver` patch → stuck, never issued `cf_clearance`
- Playwright on the CDN origin directly → 10 polls, zero cookies
- live Chrome via browsermcp → reported "Download is starting" but wrote
  **nothing** (no `.crdownload` anywhere under `~`, no entry in Chrome's
  `downloads` table) — a false positive, not a win
- 20 back-to-back Range GETs, no cookie → **0 passed, 20 × 403**

So the wall is real for automated clients, but it is a *challenge*, not a deny
— and a headed browser clears it (see below). Before the clearance existed, a
single isolated 200 appeared and was never reproducible; that was an edge node
serving before enforcement, and it is not a viable strategy.

### Cleared — this is now working

`apkdl.py harvest` opens a headed Chrome on the two modyolo file hosts and
saves the cookie the moment it is issued:

    python3 apk/scripts/apkdl.py harvest --site modyolo

A human click on each tab was all it took. Result, verified end to end:

    HEAD files-3.modyolo.com/.../YouTube+Music-9-28-51-gp-modyolo.apk
      -> 200  68,066,553 B  application/octet-stream  resumable
    download   -> /tmp/.../YouTube+Music-...apk   65M
    file(1)    -> Zip archive data   magic 50 4b 03 04  (PK..) = valid APK

The cookie survives a cold process: a fresh `python3 apk/scripts/apkdl.py ...` run
with no flags loads `~/.apkdl_cookies.json` and gets 200 straight away. One
`cf_clearance` for `.modyolo.com` covers `files-2` and `files-3` alike.

Lifetime is the usual ~45 min (IP + UA bound, see `clearance-notes.md`).
When it expires the tool starts returning 403 on verify; just re-run `harvest`.

**Note:** `download.liteapks.dev` looks similar but is neither — no challenge
and no cookie involved. It wants the `site.js` token plus a liteapks Referer
(see §2), after which it serves the real file. `harvest` therefore never
opens it; there is nothing for a human to click.

Egress here was `117.221.120.118` (BSNL, Kerala) — a residential IP, so this was
never a datacenter-range problem; the site just refuses automated clients until
a human clears the challenge once.

Cookies live at `~/.apkdl_cookies.json` (mode 0600) and are sent only to
`modyolo` / `liteapks` hosts.

## 4. Tool

    python3 apk/scripts/apkdl.py doctor                       # per-site readiness
    python3 apk/scripts/apkdl.py --find spotify               # ranked, all sites
    python3 apk/scripts/apkdl.py spotify --site apkvision     # pick a site
    python3 apk/scripts/apkdl.py apkvision:https://apkvision.org/app/.../
    python3 apk/scripts/apkdl.py spotify --site apkvision --variants
    python3 apk/scripts/apkdl.py spotify --site apkvision --verify --download downloads/
    python3 apk/scripts/apkdl.py <url> --json out.json

`--verify` does a real Range request, not a trusted label. `doctor` reports
per-site readiness so a wall is visible before you spend time resolving.

## 5. Throughput (same machine, same link)

| host | rate |
|---|---|
| files.an1.co | ~3.0 MB/s (24 Mb/s) |
| dl.apkvision.org | ~2.7 MB/s (22 Mb/s) |

Stable single-connection; that is the line speed, not a per-site cap.

## 4. 5play.org / androeed.io — static links, no cookies

Both were added to the archiver on 2026-12-14 after the FMHY sweep.

### 5play.org

`robots.txt` is a 404, so there are no crawl rules. Two pages per app:

    GET https://5play.org/en/<id>-<slug>.html                   200
        -> href="/en/download/<id>-<slug>.html"
    GET https://5play.org/en/download/<id>-<slug>.html          200
        -> href="https://<hash>.r2.cloudflarestorage.com/5play/files/
                 <YYYY-MM>/<name>.apk?X-Amz-..."
        or href="https://s1.5playdisk.com/<hash>:<YYYYMMDDHH>/files/<name>.apk"

The countdown is cosmetic: the file href is in the static HTML. The
5playdisk token embeds the hour, so the file must be fetched immediately
after the download page. Verified: `206` on Range,
`application/vnd.android.package-archive`.

Discovery is pagination: `/en/android/apps/page/N/` (24 apps per page;
45 pages of apps, 786 pages of games).

### androeed.io

`robots.txt` only disallows `/login/`, `/pm/`, `/user/`, `/search`,
`/favorites`, `/lite`. Two pages per app:

    GET https://androeed.io/app/<slug>-<id>                     200
        -> href="/download?id=<code>"
    GET https://androeed.io/download?id=<code>                  200
        -> href="https://p.androeed.io/dl?t=<base64>"

The base64 decodes to
`https://dl.androeed.io/files/<date>/<name>.apk|<expiry>|<signature>`.
`p.androeed.io` serves the APK directly (`200`, `Accept-Ranges: bytes`,
Range `206`), no redirect. Filenames come from the token, so the resolver
never needs a HEAD request.

Discovery is `https://androeed.io/sitemap.xml` ->
`sitemap-apps-1.xml` (19,988) + `sitemap-apps-2.xml` (2,145), newest
first. The archiver takes the first 250 per `--discover-pages` unit.
