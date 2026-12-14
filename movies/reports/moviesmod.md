# MoviesMod — `moviesmod.free`

**Verdict: WORKS** (headless, no browser, no login, no captcha)
Verified 2026-12-13 from this laptop. Script: [`scripts/site_moviesmod.py`](../scripts/site_moviesmod.py).

The gate is the **same implementation as UHDMovies** — `scripts/uhdmovies.py` was
reused verbatim (`gate`/`resolve`/`files`). Only MoviesMod's front half is new.

## Chain, hop by hop

| # | hop | status | note |
|---|---|---|---|
| 1 | `GET https://moviesmod.free/?s=<query>` | **403** | Cloudflare **managed challenge**: `cf-mitigated: challenge`, body `"Just a moment..."`, `cType: managed`. Fails at `impersonate` = `chrome` / `chrome124` / `safari`. |
| 1 | `GET https://moviesmod.free/wp-json/wp/v2/search?search=…` | **403** | same challenge (the REST route is explicitly protected) |
| 1' | `GET https://moviesmod.free/sitemap.xml` | **200** | **works** — served from cache. Index of `post-sitemap.xml` … `post-sitemap22.xml`. `post-sitemap.xml` alone = **1001** posts, reverse-chronological. Total catalogue ≈ 16k posts. This is the search path used. |
| 2 | `GET https://moviesmod.free/download-someones-gaze-hindi-dubbed/` | **200** (156 KB) | film page; three buttons → `https://links.modpro.blog/archives/192` (+195, +197) |
| 2' | season pages, e.g. `/download-hospital-ship-season-1-hindi-720p/` | **200** | buttons → `https://episodes.modpro.blog/archives/10262` — per-episode `?sid=` + "All Episodes Batch" |
| 3 | `GET https://links.modpro.blog/archives/192` | **200** (45 KB) | 🚀 Google Drive (Server 2) → `https://en.thenaukriadda.in/?sid=<b64>`; also ⚡ G-Direct → `gdrivepro.xyz/r.php?id=…` and 📌 → `urlflix.xyz/gets/…` (not needed) |
| 4 | `GET en.thenaukriadda.in/?sid=…` | **200** (1.1 KB) | `Set-Cookie: lp_ck_test=1`, hidden form `_lp_http` |
| 5 | `POST en.thenaukriadda.in/` `_lp_http=…` | **200** (189 KB) | `Set-Cookie: lp_ck_test=deleted…Max-Age=0`; form `_lp_http2/_lp_token/_lp_chain/_lp_hop_index` |
| 6 | `POST en.thenaukriadda.in/impact-of-technology-on-education/` | **200** (230 KB) | decoy article; JS `sc("lp-…")` cookie + `?lp_go=lp-6b1d95382d0d2` |
| 7 | `GET en.thenaukriadda.in/?lp_go=lp-6b1d95382d0d2` | **200** (1792 B) | `location.replace('https://driveseed.org/r?key=…&id=…')` |
| 8 | `GET driveseed.org/r?key=…&id=…` | **200** (437 B) | → `driveseed.org/file/<fid>` |
| 9 | `GET driveseed.org/file/3boeTNjlxyh0YbcVV2us` | **200** (19924 B) | `og:title` "Download Someones.Gaze.480p.Hindi.[Moviesmod.in].mkv - 26.02MB"; one button: **Instant Download** |
| 10 | `GET cdn.video-gen.xyz/<blob>::<sig>` | **302** | → `video-seed.dev/?url=<urlencoded google video URL>` |
| 11 | `GET video-downloads.googleusercontent.com/<blob>` | **200** | `video/mp4` |

Season packs land on `driveseed.org/list/<id>` instead of `/file/<fid>` — a **directory
of episodes** (e.g. `Hostpital.Ship.S01E01.720p.Hindi.Moviesmod.net.mkv [428.28MB]`),
not a single file. `uhdmovies.resolve()` correctly refuses those
(`no Cloud/Instant Download button on driveseed page`) rather than mis-reporting —
that is the right behaviour, the per-episode `?sid=` buttons on the *episodes* page
are the way in for TV.

## Byte verification

```
bytes_read   3,145,728        (3 MiB early break + close)
magic        00000020         -> ftyp at offset 4 (H.264/AAC, `ftypmp42isomavc1`)
content-type video/mp4
total_bytes  27,288,022       (26.02 MiB - matches the og:title size)
status       200  Range honoured, no content-range advertised
speed        0.95 MiB/s (laptop figure)
```

**Container mismatch worth knowing:** the file is named `.mkv` but the bytes are **MP4**.
Do not trust the extension from this source; trust the magic.

Transient: the same googleusercontent blob answered **400** on the first Range attempt and
**200** on the retry one minute later (fresh mint). `scripts/sweep_verify.py` now retries
without `Range` on 400/416. Treat a 400 as "re-mint", not "dead".

## Speed

**0.95 MiB/s** (laptop). googleusercontent is the bottleneck, not the gate.

## Gotchas

1. **`?s=` and `/wp-json/` are CF-managed-challenged.** Use `sitemap.xml` (+ the 22
   `post-sitemapN.xml`) as the catalogue; it is 200 and complete.
2. `?sid=` is one-shot (SOURCES.md §3) — `sids()` re-fetches the modpro page each time.
3. Two publisher hops now, not one: film page → `links.modpro.blog` → `thenaukriadda.in`.
   Anyone scraping MoviesMod who expects `?sid=` directly on the film page will find none.
