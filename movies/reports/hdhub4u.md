# hdhub4u — new18.hdhub4u.cl

**Verdict: WORKS** (image link resolution + byte-verified video, headless, no browser)

Swept: 2026-12-13. CLI host: laptop, macOS, `curl_cffi 0.17.1` (`impersonate="chrome"`).
Registry domain used: `https://new18.hdhub4u.cl` (from `domains.json`).

This site already had a working implementation in this repo (`hdhub4u_bypass.py`,
`hdhub_agent.py`, `scripts/hubcloud.py`, `scripts/hblinks.py`). The job here was to check
that the *current* registry domain still works headlessly and that the existing scripts
still resolve against it. **They do — the resolver is intact. Two entry points rotted.**

## Chain, hop by hop

Test film: *Avatar Aang: The Last Airbender (2026)*.

| # | hop | status |
|---|---|---|
| 1 | `GET https://new18.hdhub4u.cl/` | `200` (333 KB, WordPress theme `hdhub4u`) |
| 2 | search → see "Rot" below | **`?s=` is dead**; used the Typesense proxy instead, `200` |
| 3 | `GET /avatar-aang-the-last-airbender-2026-hindi-webrip-full-movie/` | `200`, 7 quality buttons parsed |
| 4 | `GET https://hubdrive.blog/file/<id>` → HubCloud drive id in plain HTML | `200` |
| 5 | `GET https://hubcloud.mov/drive/<id>` → `gamerxyt.com/hubcloud.php?...` | `200` |
| 6 | `GET gamerxyt.com/hubcloud.php?host=…&id=…&token=…` → pre-signed R2 URL | `200` |
| 7 | `GET <r2 URL>` `Range: bytes=0-3145727` | `206`, Matroska |

Intermediate hubs seen on the page: `hubdrive.blog` (direct), `hubcdn.wiki`, and
`greenmotors.club` (JS-obfuscated `?id=` — resolved through the `hblinks.lol` archive, as
before). Server hosts are unchanged from `SOURCES.md` §1: `hubcloud.mov`,
`gamerxyt.com`, `pixel.hubcloud.mov`, `fuckingfast.net`, `pixeldrain.dev`.

## Byte verification

3,145,728 bytes read per link (`Range` honoured, `206`), then the socket was closed.
Magic `1a45dfa3a34286810142f7810142f281` = Matroska on every link. `content-type:
application/octet-stream` (host does not label it; magic decides). All six hubdrive
qualities resolve and verify:

| label | HTTP | total size (Content-Range) | vs label | speed (laptop) |
|---|---|---|---|---|
| 720p 10Bit HEVC | 206 | 0.75 GiB | [770MB] ✓ | 1.34 MiB/s |
| 720p x264 | 206 | 1.05 GiB | [1GB] ✓ | 1.07 MiB/s |
| 1080p 10Bit HEVC | 206 | 1.68 GiB | [1.7GB] ✓ | 1.23 MiB/s |
| 1080p x264 | 206 | 2.18 GiB | [2.2GB] ✓ | 1.08 MiB/s |
| 1080p WEB-DL | 206 | 7.69 GiB | [7.7GB] ✓ | 1.06 MiB/s |
| 4K (2160p SDR) | 206 | 14.08 GiB | [14GB] ✓ | 0.48 MiB/s |

Laptop figure throughout — the runners in `SOURCES.md` do ~190 MiB/s aggregate.
Signed URL lifetime `X-Amz-Expires=28800` (8 h), unchanged.

## Rot found

1. **Search is broken — `?s=` is now a 302 to the homepage.** `hdhub_agent.search_site()`
   built `https://<domain>/?s=<query>`; today that answers:

   ```
   302  Location: /?t=1      (143 bytes)
   following it -> 200 homepage, 333 KB, zero post links
   ```

   So `hdhub_agent.py search/resolve` silently returns an empty candidate list and falls
   through to the archive. The site's own search UI is now a JS shell at `/search.html`
   that talks to an **open Typesense proxy**; that proxy is reachable with plain HTTP and
   no key:

   ```
   GET https://search.pingora.fyi/collections/post/documents/search
       ?q=avatar&query_by=post_title,category,stars,director,imdb_id
       &query_by_weights=4,2,2,2,4&sort_by=sort_by_date:desc&limit=15&page=1
   200  {"found":7,"hits":[{"document":{"post_title":"…","permalink":"/avatar-…/",
                                        "imdb_id":"tt18259538"}}]}
   ```

   `scripts/site_hdhub4u.py` uses this and replaces `?s=` without touching the resolver.

2. **`/wp-json/` is disabled for guests.**
   `403 {"code":"rest_disabled","message":"REST API is disabled for guests.","data":{"status":403}}`
   Not fatal (the Typesense proxy supersedes it), but it kills any plan to enumerate the
   catalogue over the WP REST API as done for `hblinks.lol`.

3. **`hubcdn.wiki` is a dead mirror.** The 480p button `https://hubcdn.wiki/file/knMvUfjBR84sr3skr56kneFpL`
   returns `200` with a 472-byte error page — *"No URL found.Failed to get data from
   gserver … File is Deleted or UnAvailable"* — and contains no `hubcloud` link, so
   `hubcdn_to_hubcloud()` correctly yields nothing. This is the site's server, not our code.

4. **The `pixeldrain.dev/u/negn6f` "PixelServer : 2" entry is not a mirror — it is the
   *expired-file* fallback.** Every HubCloud generate page carries the identical URL
   `https://pixeldrain.dev/u/negn6f`, and it `404`s. It is **not** a separate junk link: it
   is what HubCloud renders instead of a signed URL when the drive token is past its life.
   Diagnosis (reproduced on *Avatar: Fire and Ash (2025)*):

   ```
   https://hubdrive.blog/file/2456424747        200, 22,131 B, "3.02 GB"
       -> https://hubcloud.mov/drive/tydsjjw1syeljdy      200, 20,680 B, "3.02 GB"
       -> https://gamerxyt.com/hubcloud.php?...&token=…   200, 17,343 B
          body contains "Token Expired", zero r2.cloudflarestorage.com URLs,
          one "PixelServer : 2" -> pixeldrain.dev/u/negn6f
   ```

   **Consequence for the prior-art code:** `_keep()` (line 175) lists `"pixeldrain"` as a
   file host and `pick_best()` (line 393) ranks it *fifth, above `fuckingfast`*, so an
   expired file is reported as a plausible-looking `404` link rather than as an expiry.
   `pick_best()` "already prefers R2" only when an R2 link exists — when the file is dead
   there is none, and pixeldrain wins the fallback. Recommended: treat
   `pixeldrain.dev/u/` (note `/u/`, not `/u/<id>/<file>`) as an *error signal* in both
   `_keep()` and `pick_best()`, so expiry surfaces as "expired", not as a broken URL.

5. **`hubcloud.mov` / `hubcloud.ist` generate pages are now broadly `Token Expired`.**
   Same wall as Skymovies (`reports/skymovies.md`): the drive page renders fine with the
   correct filename and size, and even emits a fresh-looking
   `gamerxyt.com/hubcloud.php?...token=`, but the generate page itself answers `200`
   containing the literal string `Token Expired` and no R2 URL. This is per-file, not
   per-site — it is why one release in ten resolves to only pixeldrain decoys while the
   rest are fine. There is no fix on our side; the file has aged out of HubCloud. On
   Skymovies the same releases still download because those boards also carry GDFlix.

## Live re-check (2026-12-13, end of sweep)

The resolver still works against `new18.hdhub4u.cl`. *Dhurandhar* — 10 qualities, 4
byte-verified:

| quality | HTTP | read | total | vs label | container | speed (laptop) |
|---|---|---|---|---|---|---|
| 720p HEVC `[1.2GB]` | `206` | 3,145,728 | 1,301,803,306 (1.21 GiB) | ✓ | matroska | 2.19 MiB/s |
| 720p x264 `[1.8GB]` | `206` | 3,145,728 | 1,974,255,773 (1.84 GiB) | ✓ | matroska | 2.21 MiB/s |
| 1080p HEVC `[2.7GB]` | `206` | 3,145,728 | 2,958,573,263 (2.76 GiB) | ✓ | matroska | 2.13 MiB/s |
| 1080p x264 `[4.1GB]` | `206` | 3,145,728 | 4,386,811,137 (4.09 GiB) | ✓ | matroska | 2.17 MiB/s |

Two other titles sampled resolve 2/6 and 7/7 real links respectively (the gaps are the
expired-file case above), so the site is healthy — the failures are per-file ageing.

## Files

- `scripts/site_hdhub4u.py` — `search()` / `resolve()` / `verify()`, CLI. Reuses
  `hdhub4u_bypass.HDHub4u` for every hop after the movie page and `scripts/byteverify.py`
  for the proof. Nothing in the resolver was rewritten.

```bash
./.venv/bin/python scripts/site_hdhub4u.py search  "avatar aang"
./.venv/bin/python scripts/site_hdhub4u.py resolve "avatar aang" -q 1080p
./.venv/bin/python scripts/site_hdhub4u.py verify  "<r2 url>"
```
