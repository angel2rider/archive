# rogmovies - WORKS

**Verdict: `WORKS`** - full headless chain, byte-verified Matroska, no browser at any hop.
`https://rogmovies.beauty` is live and is a full WordPress DDL site on the same
nexdrive/vcloud skin as vegamovies. Verified 2026-12-13.

## Chain, hop by hop

| # | request | status | note |
|---|---|---|---|
| 1 | `GET /wp-json/wp/v2/posts?search=jawan` | 200 | `x-wp-total: 10`, filters correctly |
| 2 | `GET /download-hai-jawani-...-2160p-4k/` | 200 | 207,694 B film page |
| 3 | 5x `GET https://nexdrive.beer/genxfm<ID>/` | 200 | 48 KB; `[950MB]`, `[1.5GB/E]` labels |
| 4 | `GET https://vcloud.my/<slug>` | 200 | `atob(atob('<BLOB>'))` |
| 5 | `GET https://vcloud.my/<slug>?token=<b64>` | 200 | signed r2 URL |
| 6 | `GET https://<hex>.r2.cloudflarestorage.com/hub2/<name>?X-Amz-*` | **206** | 3 MiB range read |

Search quirks on this host:

- `/wp-json/wp/v2/posts?search=` **does** filter (unlike `vegamoviez.cv`, where the
  parameter is silently ignored). Match is a title LIKE, so `jawan` returns
  "Jawani"/"Jawan" titles too - rank the hits client-side.
- `/wp-json/wp/v2/search?search=` returns **403** (WAF), same as the sibling site.

## Byte verification

```
link:   https://556138dca7367763ed46eecaa4284eca.r2.cloudflarestorage.com/hub2/
        Hai.Jawani.toh.Ishq.Hona.Hai.2026.720p.ZEE5.WEB-DL.Hindi.DDP5.1.H.264-1vegamovies.tw.mkv?X-Amz-...
GET     Range: bytes=0-3355443
status  206
content-type: application/octet-stream
content-range: bytes 0-3355443/993463099
total   993,463,099 bytes = 947 MiB   (page label says "[950MB]" -> matches)
read    3,145,728 bytes, then connection closed
magic   1a45dfa3a34286810142f7810142f281   -> Matroska (MKV) confirmed
```

Also checked at 1080p: total `2,630,428,446` B (2.45 GiB), `206`, same magic.

## Speed

**1.77 MiB/s** on a 3 MiB range read (0.39-0.71 MiB/s measured on the sibling
vegamovies link in the same session). This is a **laptop figure** - a home connection.
`Range` is honoured with `206` + correct `Content-Range`; the reader still breaks at 3 MiB.

## Notes worth carrying forward

- The signed URL is **SigV4 on a raw `r2.cloudflarestorage.com` bucket**, not the
  `pub-*.r2.dev` shape. `X-Amz-Expires=10800` (3 h). Both shapes are handled by
  `vcloud.py`.
- The bucket hash `556138dca7367763ed46eecaa4284eca` is **identical to the one
  vegamovies serves**, and the file names carry a `-1vegamovies.tw` release suffix.
  These two sites are the same operator on the same object store - one content pool.
- Series pages use per-episode size tags (`[1.5GB/E]`); the size parser allows the
  `/E` qualifier, so treat those totals as per-episode, not per-season.
- 8 other mirrors are listed per wrapper (`gofile`, `1fichier`, `megaup`, `vikingfile`,
  `transfer.it`, `vegadrive`, `filebee`, `fastdl`); none were needed.

## Files

- `scripts/site_rogmovies.py` - `search()` / `films()` / `resolve()` / `find()` + CLI.
- Reuses `scripts/vcloud.py`: `film_buttons()` (button+label extraction, added for this
  skin), `wp_search()`, and `resolve()` for the vcloud hop.

```
.venv/bin/python scripts/site_rogmovies.py search "jawan" --limit 5
.venv/bin/python scripts/site_rogmovies.py films <film-url>
.venv/bin/python scripts/site_rogmovies.py find "Hai Jawani Toh Ishq Hona Hai" --quality 720p --verify
```
