# MoviesDrive — `new6.moviesdrive.cyou`

**Verdict: WORKS** (headless, no browser, no login, no captcha)
Verified 2026-12-13 from this laptop. Script: [`scripts/site_moviesdrive.py`](../scripts/site_moviesdrive.py).

## Chain, hop by hop

| # | hop | status | note |
|---|---|---|---|
| 1 | `GET https://new6.moviesdrive.cyou/wp-json/wp/v2/search?search=Proxies+2026&per_page=5` | **200** | WordPress REST search is **open** here (unlike `moviesmod.free`, whose `?s=`/`/wp-json/` sit behind a Cloudflare managed challenge). Returns `{title,url}` per release. |
| 1b | `GET /wp-json/wp/v2/posts?per_page=100&page=N&_fields=id,title,link,date` | **200** | full enumeration, ~8-15 new posts/day |
| 2 | `GET https://new6.moviesdrive.cyou/proxies-2026-web-dl-hindi-dd5-1-english-480p-720p-1080p-2160p-4k-sdr-x264-esubs-full-movie/` | **200** (70 KB) | film page |
| 3 | quality buttons `</a>` → `https://mdrive.lol/archive/<id>/` | — | one archive page per quality, label carries `[ 580MB ]`-style size. **Note:** the *same* film page also carries `hubcloud.ist/drive/search-recover.php?from_ac=…&q=<b64>` buttons; those land on a JS-only search shell (`hubcloud.mov/drive/search-recover.php`) that renders results client-side → not usable headless. Use the `mdrive.lol` buttons. |
| 4 | `GET https://mdrive.lol/archive/27643/` | **200** (38 KB) | plain HTML, **no cipher**: `href="https://hubcloud.mov/drive/1msj2fsgjvq1k3n"` (hubcloud ids only; a minority of archives also carry `https://gdflix.vip/file/<fid>`) |
| 5 | `GET https://hubcloud.mov/drive/<hid>` | **200** (20 KB) | → `https://gamerxyt.com/hubcloud.php?host=hubcloud&id=<hid>&token=<b64>` |
| 6 | `GET https://gamerxyt.com/hubcloud.php?…` | **200** (17 KB) | → pre-signed AWS SigV4 R2 URL, `X-Amz-Expires=28800` |
| 7 | `GET <r2 URL>` Range `bytes=0-3145727` | **200** | file bytes |

Steps 5-6 are `scripts/hubcloud.py::resolve()` verbatim — nothing was rewritten.

## Byte verification

```
bytes_read   3,145,728          (3 MiB, early break + close - never a whole film)
magic        1a45dfa3           Matroska
content-type application/octet-stream
total_bytes  1,023,545,204      (976 MiB) 880p row; the 480p row is 520,247,590 (496 MiB)
status       200  (R2 answers 200, not 206 — Range is honoured but not advertised)
```

Both rows verified independently:
* 480p `Proxies.2026.480p.WEB-DL.Hindi-English.ESub.x264-MoviesDrives.mov.mkv` — 520,247,590 B
* 720p `Proxies.2026.720p.10Bit.WEB-DL.Hindi.5.1-English.HEVC.ESub.x265-MoviesDrives.mov.mkv` — 1,023,545,204 B

## Speed

**0.50 MiB/s** sustained on the 3 MiB probe. This is the *laptop* figure from this
machine, not a runner number; R2 has plenty of headroom (SOURCES.md measures
~190 MiB/s aggregate on GitHub Actions).

## Gotchas found

1. **Stale archives are a trap.** `mdrive.lol/archive/<old-id>/` pages still render
   perfectly but their `hubcloud.mov/drive/<hid>` mints `Token Expired`, and their
   `gdflix.vip/file/<fid>` mints a `video-downloads.googleusercontent.com` URL that
   answers **HTTP 400** (quota/expiry, not IP binding — reminting in the same session
   returns the identical blob). Always resolve, never trust a captured link.
   Example: Thunderbolts 2025 archive 13934 → both dead; Proxies 2026 archive 27643/27644 → both live.
2. `mdrive.lol` is itself WordPress, with `/wp-json/wp/v2/posts` open — the cheapest
   bulk catalogue for this site.
3. The film page's `hubcloud.ist` buttons are a **decoy** for headless clients (see hop 3).

## Interchangeability

Same hub stack as 4KHUBHub/multishows (`scripts/hubcloud.py`), so this source is
interchangeable with those for the catalogue, and adds a WordPress search that the
`hblinks.lol` mirror does not have.
