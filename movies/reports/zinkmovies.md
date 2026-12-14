# zinkmovies — new6.zinkmovies.mobi → new3.zinkmovies.casa

**Verdict: WORKS** (WP REST search → `/file-dl/` gate → HubCloud → signed R2 → Matroska)

Swept: 2026-12-13. Laptop, `curl_cffi 0.17.1`.

## Domain rotation (registry is stale)

`new6.zinkmovies.mobi` answers **`301` → `https://new3.zinkmovies.casa/`** on every path
(`/`, `/wp-json/`, `/sitemap.xml`, `?s=`), so every probe on the registry host returns the
same 80,839-byte body — the *redirected* homepage. The live origin is
**`https://new3.zinkmovies.casa`**, which is a normal WordPress install.

`domains.json` should point zinkmovies at `new3.zinkmovies.casa` (or the sweep should
follow the redirect, as this module does).

## Chain, hop by hop

Test: *Fall 2: Deadpoint (2026)*, 1080p.

| # | hop | detail | status |
|---|---|---|---|
| 1 | `GET https://new3.zinkmovies.casa/wp-json/wp/v2/search?search=fall+deadpoint` | title + permalink, open, no key | `200` |
| 2 | `GET /fall-2-deadpoint-2026/` | film page | `200` (86 KB) |
| 3 | anchors `href="/file-dl/<hash>/"` — *"720p 10BIT HEVC [661.13 MB]"*, one per quality | own-domain gate | — |
| 4 | `GET /file-dl/<hash>/` e.g. `…/file-dl/8b8dcc37/` | gate page (57 KB) | `200` |
| 5 | inside `.server-buttons`: `https://hubcloud.mov/drive/<id>` | plain anchor in HTML | — |
| 6 | `scripts/hubcloud.resolve()` → `hubcloud.mov` → `gamerxyt.com/hubcloud.php` → signed R2 | proven chain, reused unchanged | `200` |
| 7 | `GET <r2 URL>` `Range: bytes=0-3145727` | | `206` |

Notes on the gate page: it also ships a JS `md_resolve_hubcloud` helper that POSTs to
`wp-admin/admin-ajax.php` to pre-resolve extra mirrors, and hides GDFlix buttons until
load. **None of that is needed** — the `hubcloud.mov/drive/<id>` anchor is plain HTML, so
the chain is fully static. There is also a `playdrive.vip/e/<id>` "WATCH ONLINE" embed
(streaming only, not a download).

## Byte verification

Two independent qualities, both `206`, 3,145,728 bytes read, closed early:

| quality | total size | vs label | container | speed (laptop) |
|---|---|---|---|---|
| 1080p 10BIT HEVC | 2,524,559,771 B (2.35 GiB) | `[2.35 GB]` ✓ | matroska | 0.89 MiB/s |
| 2160p MULTI SDR 10Bit HEVC | 20,831,310,790 B (19.40 GiB) | `[19.4 GB]` ✓ | matroska | — |

Magic `1a45dfa3a34286810142f7810142f281` on both. Filename on the 4K object confirms
content: `Fall 2 - Deadpoint 2026 2160p 10bit SDR MA WEB-DL HEVC x265 [Hindi-Tamil-Telugu …]`.
Speed is a laptop figure; runners in `SOURCES.md` do ~190 MiB/s aggregate.

## Blocker

None. Fully headless — no captcha, no cookie handshake, no timer to wait out.

## Files

- `scripts/site_zinkmovies.py` — `search()` / `quality_pages()` / `resolve()`, CLI.
  Reuses `scripts/hubcloud.py` unchanged (this site emits exactly the drive pages it
  already knows) and `scripts/byteverify.py` for the proof. `live_base()` follows the
  registry host's redirect so the stale domain entry is not a failure mode.

```bash
./.venv/bin/python scripts/site_zinkmovies.py search  "fall deadpoint"
./.venv/bin/python scripts/site_zinkmovies.py resolve "fall deadpoint" -q 2160p
```
