# bollyflix - WORKS

**Verdict: `WORKS`** - full headless chain, byte-verified Matroska, no browser at any hop.
`https://new1.bollyflix.tours` is live, WordPress with a working REST API, and its
`🚀 Google Drive` buttons are a thin redirector into the **already-proven GDFlix chain**.
Verified 2026-12-13.

## Chain, hop by hop

| # | request | status | note |
|---|---|---|---|
| 1 | `GET /wp-json/wp/v2/posts?search=jawan` | 200 | `x-wp-total: 11`, filters correctly |
| 2 | `GET /jawan-2023-hindi-movie/` | 200 | 130,415 B; one `<h5>` label per rung, 2 anchors each |
| 3 | `GET https://dl.fastdlserver.site/?id=<b64>&type=file` | **302** | -> `https://gdflix.dev/file/<fid>` |
| 4 | `GET https://gdflix.dev/file/<fid>` | **302** | -> `https://new11.gdflix.io/file/<fid>` |
| 5 | `POST https://new11.gdflix.io/mfile/<fid>` | 200 | `action=instant&key=<40hex>&action_token=` -> `{"error":false,"url":...}` |
| 6 | `GET https://video-downloads.googleusercontent.com/...` | 200 | streamed, early break |

**No new crypto.** Steps 4-6 are `scripts/gdflix.py` verbatim (`resolve(fid)` /
`probe()`). The only site-specific code is locating the quality rungs. The page even
carries an HTML comment naming the fallback:
`<!-- Replace With Previous Path incase if anything Goes Wrong https://new.gdflix.cfd/goto/token/ -->`
which confirms fastdlserver is a deliberate GDFlix redirector.

## Byte verification

```
link:   https://video-downloads.googleusercontent.com/ADGPM2mDvP007ZQeMXro1YjePw3...
GET     (no Range -- Google ignores it, so stream and close early)
status  200
content-type: video/mkv
total   1,452,624,777 bytes = 1.35 GiB   (page label "[1.4GB]" -> matches)
read    4,194,304 bytes, then connection closed
magic   1a45dfa3a34286810142f781   -> Matroska (MKV) confirmed
```

Second, independent rung (Tarzan & Jane 2002 1080p 10bit) also verified:
**1,424,888,195 bytes** (1.33 GiB, label `[1.4GB]`), 4,209,809 B read, `1a45dfa3`,
`video/mkv`.

## Speed

**0.8 - 1.3 MiB/s** streaming from `googleusercontent`. This is a **laptop figure** from a
home connection; per SOURCES.md §2 the same minted URL does 8.4-11 MiB/s on a runner.
`Range` is ignored by this host, so the reader streams and hangs up at ~4 MiB.

## Two link types per rung

- `🚀 Google Drive` -> `dl.fastdlserver.site/?id=<b64>&type=file` - **the working path**
  (GDFlix). The `id` is base64 but is an opaque handle, not a ciphertext; the redirect
  reveals the `fid`, so decoding it is unnecessary.
- `🔗 Download Links` -> `linksmod.top/view/<code>` - a 12,041 B second mirror list
  ("View Links - LinksMod"). Not needed; left un-walked as a fallback.

## Critical delivery caveat (unchanged from SOURCES.md §2)

The minted Google URL is bound to the **IP + session that minted it**, and it dies when
that file's Google quota is exhausted. Both failures surface as **HTTP 400**. So the
mint and the download must happen in the **same process**; `hub-gdflix.yml` is the runner
that does this correctly and returned `RESULT: VERIFIED`.

## Files

- `scripts/site_bollyflix.py` - `search()` / `films()` / `gdflix_fid()` / `resolve()` /
  `find()` + CLI. Imports `scripts/gdflix.py` unchanged.

```
.venv/bin/python scripts/site_bollyflix.py search "jawan" --limit 5
.venv/bin/python scripts/site_bollyflix.py films <film-url>
.venv/bin/python scripts/site_bollyflix.py find "Jawan" --year 2023 --quality 720p --verify
```
