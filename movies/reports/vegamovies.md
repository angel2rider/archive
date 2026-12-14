# vegamovies - WORKS

**Verdict: `WORKS`** - full headless chain, byte-verified Matroska, no browser at any hop.
Registry entry `1vegamovies.shop` is a decoy; the live site is `vegamoviez.cv`.
Verified 2026-12-13.

## Domain caveat (the thing that made this look broken)

`1vegamovies.shop` returns a 18,909-byte **static decoy landing page** - no search, no
catalogue, 9 links total, all pointing at `1vegamovies.tw` (which serves the *same*
decoy byte-for-byte). `/wp-json/`, `/sitemap.xml`, `/robots.txt`, `?s=` all 404.

The real site hangs off the shop's own redirect parameter:

```
GET https://1vegamovies.shop/?re=vg&t=2     200 -> 302 -> https://vegamoviez.cv/
```

`vegamoviez.cv` is a full WordPress DDL site: **14,278 releases**, 173 categories.
This is now discovered at runtime by `live_base()` in the module, so a future rotation
only needs a new registry value.

## Chain, hop by hop

| # | request | status | note |
|---|---|---|---|
| 0 | `GET https://1vegamovies.shop/?re=vg&t=2` | 200 (302 in chain) | decoy -> live |
| 1 | `GET https://vegamoviez.cv/ts-search.php?q=endgame` | 200 | Typesense proxy, `{"found":5,"hits":[...]}` |
| 2 | `GET /download-avengers-endgame-encore-2026-.../` | 200 | 105,440 B film page |
| 3 | 8x `GET https://nexdrive.beer/genxfm<ID>/` | 200 | 48,664 B; quality + `[size]` label |
| 4 | `GET https://vcloud.my/<slug>` | 200 | 28,617 B; `atob(atob('<BLOB>'))` |
| 5 | `GET https://vcloud.my/<slug>?token=<b64>` | 200 | 28,163 B; signed r2 URL |
| 6 | `GET https://pub-<hash>.r2.dev/<key>?token=<epoch>` | **206** | 3 MiB range read |

**Search warning**: `/wp-json/wp/v2/posts` enumerates fine (`x-wp-total: 14278`) but the
REST `?search=` parameter and `/wp-json/wp/v2/search` are both dead - `search=` is
silently **ignored** (returns latest posts) and `/wp-json/wp/v2/search` returns **403**.
`/search.html?q=` is a JS shell that always serves 21,190 bytes. The only working search
is the `/ts-search.php` proxy with `Referer: /search.html`.

**Decode**: the vcloud blob is a plain double base64 - no per-session key, no ROT13:

```python
s1 = b64d(BLOB)              # -> base64 text
s2 = b64d(s1)                # -> https://vcloud.my/<slug>?token=<b64>
```

The `?token=` on the final object URL is a **unix-epoch expiry**, not a signature.
Two signed-URL shapes are live and both are handled:
`pub-<32hex>.r2.dev/<key>?token=<epoch>` (public bucket) and
`<hex>.r2.cloudflarestorage.com/hub2/<name>?X-Amz-*` (SigV4, `X-Amz-Expires=10800`).

## Byte verification

```
link:   https://pub-49bc80d5bfe4414dade93b4212e38c77.r2.dev/d7e3eaf980dc4e29e49ba3c6cc2d18ef?token=1797100411
GET     Range: bytes=0-3355443
status  206
content-type: application/octet-stream
content-range: bytes 0-3355443/3302664546
total   3,302,664,546 bytes = 3.08 GiB   (matches the page label "[3.1GB]")
read    3,145,728 bytes, then connection closed
magic   1a45dfa3a34286810142f7810142f281   -> Matroska (MKV) confirmed
```

Second, independent link (different vcloud slug, SigV4 shape) also verified:
`Avengers.Endgame.2019...720p.10Bit.HEVC...mkv`, **776,802,056 bytes**, `1a45dfa3`.

## Speed

**0.39 - 0.71 MiB/s** on 3 MiB range reads (three runs). This is a **laptop figure** from
a home connection - the same link on the GitHub runners should do ~50-190 MiB/s. `Range`
is honoured (`206` + correct `Content-Range`), so no early-break trick was needed, though
the reader still breaks at 3 MiB.

## Yield

8 quality rungs per film (480p/720p x4 variants/1080p x2/2160p), each with its own
nexdrive wrapper, all resolving to vcloud. 9 mirrors are listed per wrapper but only
`vcloud.my` was needed; `fastdl.beer`, `vegadrive`, `filebee`, `gofile`, `1fichier`,
`megaup`, `vikingfile` and `transfer.it` are present as alternates.

Some slugs serve **pixeldrain** instead of r2 (e.g. `Avengers Endgame (2019)` 720p on the
first slug tried); the r2 object was still on the tokened page, so the resolver found it.
When only pixeldrain exists the module returns that URL flagged in `notes`.

## Files

- `scripts/vcloud.py` - **new reusable module**. The vcloud stack was not covered by any
  existing module (`gmdecrypt.py` is the greenmotors cipher, `hubcloud.py` is
  `hubcloud.mov/drive`). `resolve(url)` returns `.as_dict()`; CLI with `--verify`.
- `scripts/site_vegamovies.py` - `search()` / `films()` / `resolve()` / `find()` + CLI.

```
.venv/bin/python scripts/site_vegamovies.py search "endgame"
.venv/bin/python scripts/site_vegamovies.py films <film-url>
.venv/bin/python scripts/site_vegamovies.py resolve <film-url> --quality 1080p --verify
.venv/bin/python scripts/site_vegamovies.py find "Avengers Endgame" --year 2019 --quality 720p --verify
```
