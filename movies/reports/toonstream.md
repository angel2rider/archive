# toonstream — toonstream.us

**Verdict: WORKS** (JSON search → series/episode → one-POST 24 h unlock → download hub →
Cloudflare-Workers CDN, `206 video/x-matroska`). No browser needed at any hop.

Swept: 2026-12-13. Laptop, `curl_cffi 0.17.1`.

This is the easiest site of the cluster, exactly as the brief predicted for
anime/streaming sites: real `.mkv` files under a CDN with `Range` support and a correct
`content-type`.

## Chain, hop by hop

Test: *One Punch Man* S01E01 (and *The Last: Naruto the Movie*).

| # | hop | detail | status |
|---|---|---|---|
| 1 | `GET /search/all?q=one+punch+man` | `{"count":2,"data":[{"title","type","url"}]}` | `200` |
| 2 | `GET /series/one-punch-man` | 12 `/episode/<slug>-1xN/` links | `200` |
| 3 | `GET /episode/one-punch-man-1x1/` | **gate page** — "24-Hour Access Redirect System", 16,459 B | `200` |
| 4 | `POST /api/access/ads/verify` `{"returnTo":"/episode/…"}` | `{"success":true,"active":true,"expiresAt":"…"}` + `access_device`, `access_token` cookies | `200` |
| 5 | `GET /episode/one-punch-man-1x1/` again | real page, 140,849 B: player iframes + download hub | `200` |
| 6 | download hub → `https://filesforever.link/file/e786is0` | | `200` |
| 7 | → `302 https://pro.theneozen.com/files/u0_…` | page title `[Toonhub4u] One Punch Man S01E01 480p x264 BluRay` | `200` |
| 8 | page contains `const fileurl = "https://icy-feather-221c.jakcminasi.workers.dev/?id=<token>&name=<file>.mkv"` | literal text, no obfuscation | — |
| 9 | `GET <workers.dev URL>` `Range: bytes=0-3145727` | | `206` |

### The 24-hour gate is not a browser gate

The gate page says *"Please SKIP AD once or twice every 24 hours"* and *"Pick a shortener
to solve"*, and loads `jwplatform` + a `shortenerList` of servers at
`/access/shortener/<id>?returnTo=`. That is all client-side theatre. The page's own
`continueWithAds()` handler does:

```js
let seconds = 3;                                    // just a setInterval countdown
timer = setInterval(() => { seconds--; if (seconds <= 0) activateAdsAccess(); }, 1000);
…
const data = await apiRequest("/api/access/ads/verify", {
  method: "POST", headers: {"Content-Type": "application/json"},
  body: JSON.stringify({ returnTo })
});
```

So the 3 seconds are a `setInterval`, and the endpoint takes nothing but `returnTo`.
Reproduced with plain HTTP:

```
POST /api/access/ads/verify   {"returnTo":"/episode/one-punch-man-1x1/"}
200 {"success":true,"active":true,"message":"24-hour access activated!",
     "expiresAt":"2026-12-13T06:43:00.583Z","redirect":"/episode/one-punch-man-1x1/"}
```

Cookies issued: `access_device=c60557ff-…`, `access_token=c51917e7…`. Afterwards
`/api/access/status` → `{"active":true}` and the episode page renders fully. One POST per
24 h per device — the gate is durable, so a job must re-unlock once a day.

## Byte verification

Direct file from the Workers CDN, `Range` honoured:

| file | HTTP | bytes read | total | container | content-type | speed (laptop) |
|---|---|---|---|---|---|---|
| One Punch Man S01E01 **480p** | `206` | 2,097,152 | 133,557,903 (127.4 MiB) | matroska | `video/x-matroska` | 0.77 MiB/s |
| One Punch Man S01E01 **720p** | `206` | 3,145,728 | 225,874,061 (215.4 MiB) | matroska | `video/x-matroska` | 0.93 MiB/s |

Magic `1a45dfa3a34286810142f7810142f281` on both. Unlike the HubCloud hosts, this CDN
labels the type correctly (`video/x-matroska`). Filenames confirm the release:
`[Toonhub4u] One Punch Man S01E01 720p HD BluRay Multi Audio ESub.mkv`.
Laptop figures.

## The four mirrors (only one is needed)

| mirror | state |
|---|---|
| `filesforever.link/file/<id>` → `pro.theneozen.com/files/<id>` | **works**, `const fileurl` in plain JS |
| `rubystm.com/d/<id>.html` (Streamtape clone, redirects to `nuvorel.top`) | no static `videolink`/`botlink` div in the HTML — JS-only player, no `get_video` string to rebuild |
| `vidmoly.me/dl/<id>` | **NO_BROWSER_PATH**: `403`, `Just a moment...` (managed Cloudflare challenge, 5,852 B) |
| `download.openx.xyz/?v=<id>` | `200` 829 B `Loading...` shell, JS only |

`vidmoly` is the one true blocker on the site and it applies only to that mirror — the
filesforever path carries the same episode, so nothing is lost.

Also present on every title page: `/movies/<slug>` for films (same JSON search, `type:
"movie"`), and the film pages use the identically-shaped 4-mirror download hub.

## Catalogue notes

- Search returns `count` + up to a few results; the human "More results" page is
  `/s?q=` (HTML), which the JSON API makes unnecessary.
- `/home` is a 237 KB index; `/sitemap.xml` and `/wp-json/` are `404` (not WordPress).
- Series have per-episode pages (`-1xN`); the module takes the first episode of a series
  when handed a bare title.

## Files

- `scripts/site_toonstream.py` — `search()` / `episodes()` / `unlock()` / `get_page()`
  (auto-unlocks once on a gate) / `resolve()`, CLI. Only new dependency is
  `scripts/byteverify.py`.

```bash
./.venv/bin/python scripts/site_toonstream.py search   "one punch man"
./.venv/bin/python scripts/site_toonstream.py unlock
./.venv/bin/python scripts/site_toonstream.py resolve  "/episode/one-punch-man-1x1/"
```
