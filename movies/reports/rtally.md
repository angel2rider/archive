# Rtally — `rtally.site`

**Verdict: WORKS.** End-to-end headless, no browser, no gate, Range-honouring direct file.
Verified 2026-12-13. Script: [`scripts/site_rtally.py`](../scripts/site_rtally.py).

## 0. What it is

A **Sanity-CMS + Next.js** catalogue (`rtally.site`, canonical links under `rtally.link`).
It is *not* WordPress: `/wp-json/wp/v2/search` → **404**, `?s=` → nothing, and
`/sitemap.xml` is a single 94-entry urlset of **category** pages only (`/types/movie`,
`/languages/urdu`, …). There is no search endpoint at all — `/post/<slug>` is a direct
hit test, and that is enough.

## 1. Chain, hop by hop

| # | hop | status | note |
|---|---|---|---|
| 1 | `GET https://rtally.site/post/maarrich` | **200** (162 KB) | Next.js RSC payload; the whole Sanity document is inlined |
| 2 | parse `small` / `medium` / `large` | — | each is a **backtick-delimited triple of host URLs** for that quality tier |
| 3 | `GET https://vcloud.my/3fa1nmjupyu59yw` | **200** (28 KB) | "Generate Download Link" is *not* AJAX — the target is a **double-base64 constant** in inline JS: `atob(atob('YUhSMGNITTZMeTky…'))` |
| 4 | decode twice | — | `https://vcloud.my/3fa1nmjupyu59yw?token=eWpaRUo1K2d5SjQyMlBra2QxTkxOaFNIVms4eUlsL1BRTG9sczlCTVNWZz0=` |
| 5 | `GET …?token=…` | **200** (28 KB) | the unlocked page: `gpdl2.hubcloud.mov/?id=<blob>::<sig>` **and** `pixeldrain.dev/u/<pid>` ×2 |
| 6 | `GET https://pixeldrain.dev/api/file/2fDzut5b?download` | **206** | raw file bytes |

The tier field, verbatim from the post payload:

```
"small":  https://vcloud.my/-z5ziiub10bw0wz`https://one.vegadrive.app/s/tVu7voWoj6oU`https://filebee.live/file/6b1c6964687b1ded02c9f664
"large":  https://vcloud.my/3fa1nmjupyu59yw`https://one.vegadrive.app/s/LUsJ4qtApokG`https://filebee.live/file/6b1c6042687b1ded02c9adf3
```

## 2. Byte verification

```
status        206  (Range honoured)
content-range bytes 0-3145727/3785240876
bytes_read    3,145,728
magic         1a45dfa3        Matroska
content-type  video/matroska
filename      Maarrich.2022.1080p.HS.WEB-DL.Hindi.DDP5.1.H.264-VegaMoviez.TV.mkv
```

**1.76 MiB/s** on a 3 MiB probe (laptop figure; a second probe measured 1.57 MiB/s).
Total size 3.53 GiB matches the `Size` string on the vcloud page, so the metadata and the
bytes agree.

## 3. The two dead legs (do not retry these)

* **`one.vegadrive.app/s/<id>`** — the `/s/` page needs a Laravel session; every
  `/d/<id>/<provider>` route (`gofile`, `transferit`, `buzzheavier`, `vikingfile`,
  `telegram`) **302s straight back to `/s/<id>`** unless you first load `/s/` and replay
  its `csrf-token`/cookies. With a session it does work but only forwards you to a
  *third-party locker*:
  `…/__vega_bridge/link/<key>?provider=gofile` → `https://gofile.io/d/urJwbCEh`,
  `provider=buzzheavier` → `https://bzzhr.co/47fvzbawdcxf`,
  `provider=vikingfile` → `https://vikingfile.com/f/g6sRquHzQH`,
  `provider=transferit` → `https://transfer.it/t/DFIvzehBRLjA`.
  Of those, **buzzheavier serves Cloudflare Turnstile** (`challenges.cloudflare.com/turnstile/v0/api.js`
  in the page) and **`vik1ngf1le.online/fast-download/<name>` returns `text/html`**, i.e.
  an interstitial, not bytes. Gofile now wants a guest account token. All out of scope;
  pixeldrain already gives the same file without any of it.
* **`filebee.live/file/<id>`** → `new5.filepress.lat/file/<id>` — FilePress, already
  excluded in `reports/SOURCES.md` (needs a Google identity).
* **`gpdl2.hubcloud.mov/?id=<blob>::<sig>`** → `302 https://gpdl2.rohitkiskk.workers.dev/?id=…`
  → **200 `text/html`, 18,506 B, magic `3c21444f`** (`<!DO`) — a player page, not a file.
  Keep it as a *fallback* only; pixeldrain is the real answer.

## 4. Gotcha worth remembering

The vcloud token page advertises **two** pixeldrain ids and the first one in markup is a
dead decoy ("PixelServer : 2"):

```
https://pixeldrain.dev/u/negn6f         -> GET /api/file/negn6f  404 {"success":false,…}
https://pixeldrain.dev/u/2fDzut5b       -> GET /api/file/2fDzut5b 206  (the real one)
```

`site_rtally.py` resolves this with a **1-byte `Range: bytes=0-0` probe per candidate**
and picks the first that is not 404. Never trust the `href` you read first.

## 5. Also true

PixelDrain's public API (`/api/file/<id>?download`) sends the **entire** file and
ignores nothing — probe it with `stream=True` and an early break, or you will pull 3.5 GB.
