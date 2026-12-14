# dudefilms - WORKS

**Verdict: `WORKS`** - full headless chain, byte-verified Matroska, no browser at any hop.
`https://dudefilms.tours` is live WordPress; its buttons point at **`dflinks.cc`, which is
a HubCloud mirror**. Two hops, both handled by modules that already existed.
Verified 2026-12-13.

## Chain, hop by hop

| # | request | status | note |
|---|---|---|---|
| 1 | `GET /wp-json/wp/v2/posts?search=jawan` | 200 | `x-wp-total: 4`, filters correctly |
| 2 | `GET /fall-2-deadpoint-2026-.../` | 200 | 177,862 B; one `<h4>` label per rung |
| 3 | `GET https://dflinks.cc/archives/34758` | 200 | 121,770 B, `"DudeFilms Link"` in title |
| 4 | `GET https://hubcloud.mov/drive/qukn0ejiebroeek` | 200 | `gamerxyt.com/hubcloud.php` generate page |
| 5 | `GET https://gamerxyt.com/hubcloud.php?host=…&id=…&token=…` | 200 | pre-signed SigV4 already in the HTML |
| 6 | `GET https://546c8ffd….r2.cloudflarestorage.com/hub/<key>?X-Amz-*` | **206** | 3 MiB range read |

Steps 4-5 are `scripts/hubcloud.py` verbatim. **No new crypto, no new module.**

## Byte verification

```
link:   https://546c8ffdbedbf139564599cac30e9eca.r2.cloudflarestorage.com/hub/1554e06c023095855c8dec521f61a429?X-Amz-...
GET     Range: bytes=0-3355443
status  206
content-type: application/octet-stream
content-range: bytes 0-3355443/3129922513
total   3,129,922,513 bytes = 2.91 GiB   (page label "[2.9GB]" -> matches)
read    3,145,728 bytes, then connection closed
magic   1a45dfa3a34286810142f781   -> Matroska (MKV) confirmed
```

Filename comes from `response-content-disposition`:
`Fall.2-Deadpoint.2026.1080p.BluRay.Hindi.English.ESub-DudeFilms.to.mkv`.
`X-Amz-Expires=28800` (8 h), same as the 4khdhub-sourced hubcloud links.

## Speed

**0.52 MiB/s** on a 3 MiB range read - a **laptop figure** from a home connection.
`Range` honoured (`206` + correct `Content-Range`), reader still breaks at 3 MiB.

## Mirrors on a dflinks page

`dflinks.cc/archives/<id>` is a small mirror list, all resolvable with existing modules:

| label | host | module |
|---|---|---|
| `HubCloud(Fast-Server)` | `hubcloud.mov/drive/<id>` | **`hubcloud.py` - used** |
| `G-Drive (Login)` | `gdflix.vip/file/<fid>` | `gdflix.py` |
| `FXShare` | `www.fxcloud.workers.dev/file/<id>` | not walked |
| `FileBee(Fast-Server)` | `filebee.live/file/<id>` | not walked |
| `One Click Download` | `gofile.io/d/<id>` | not walked |
| `Other Download Links` | `new3.multicloudlinks.com/view/<id>` | not walked |

The `G-Drive (Login)` label is misleading - GDFlix needs **no** login (SOURCES.md §2).

## Resilience note

HubCloud drive ids from **older** archives are expired server-side (the established
pattern - SOURCES.md §1 notes the hblinks catalogue is newest-180-days only). On
`Jawan (2023)` the hubcloud hop answered `token expired`, and the module **fell back
to the GDFlix link automatically** and still returned a working file with
`backend: "gdflix"` in the output. Both backends are wired; hubcloud is tried first.

## Files

- `scripts/site_dudefilms.py` - `search()` / `films()` / `mirrors()` / `resolve()` /
  `find()` + CLI. Imports `hubcloud.py` and `gdflix.py` unchanged.

```
.venv/bin/python scripts/site_dudefilms.py search "jawan" --limit 5
.venv/bin/python scripts/site_dudefilms.py mirrors https://dflinks.cc/archives/34758
.venv/bin/python scripts/site_dudefilms.py find "Fall 2" --quality 1080p --verify
```
