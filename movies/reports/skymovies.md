# skymovies — new6.skymovieshd.clinic

**Verdict: WORKS** via GDFlix (search.php → film page → howblogs board → gdflix ⇒ 4 MiB Matroska).
HubCloud is *present* on the same boards but frequently expired. Fully headless.

Swept: 2026-12-13. Laptop, `curl_cffi 0.17.1`.

## What this site actually is

An old wap-era PHP catalogue — **no WordPress, no `/wp-json/`, no JSON API** — that
outsources every file to an off-site "link board" at `howblogs.xyz`, which is a plain
list of third-party hosts. The registry host `new6\.skymovieshd.clinic` does serve
pages; its `sitemap.xml` is a flat `<urlset>` of 500 movie pages (the newest 47 are 2026).

Entry points that do work headlessly:

- `GET /search.php?search=<q>&cat=All` → the site's own search, `200`, returns `/movie/…` links.
- `GET /sitemap.xml` → `200`, 107 KB, 500 `<loc>` entries (free catalogue; no sitemap index).

## Chain, hop by hop

Test: *Bhootam Bhayyam (2026)* 1080p — and 5 releases across 2026 titles.

| # | hop | detail | status |
|---|---|---|---|
| 1 | `GET /search.php?search=bhootam+bhayyam&cat=All` | movie links | `200` |
| 2 | `GET /movie/Bhootam-Bhayyam-(2026)-Marathi-1080p-HDRip-…-[3GB].html` | film page, 10 KB | `200` |
| 3 | anchors (`href='…'`, **single quotes**) → `https://howblogs.xyz/94c5ff` (labelled "Google Drive Direct Links", "SERVER 01"…) | | — |
| 4 | `GET https://howblogs.xyz/94c5ff` | "Linker Taker" board | `200` |
| 5 | board carries `gdflix.dev/file/LFIyKJIrZM7OPQz` **and** `hubcloud.ist/drive/as1zujrujrizst7`, `hubdrive.pics/file/3080434824`, `new16.drivehub.cfd/file/…` | | — |
| 6 | `scripts/gdflix.resolve(fid)` → `POST https://new11.gdflix.io/mfile/<fid>` `action=instant, action_token=""` | proven chain | `200` |
| 7 | `GET <googleusercontent URL>` | streams | `200` |

### Two link sets per film — pick the right one

Each film page has **two kinds of board**, and they are not equal:

- **`SERVER 01..06` / `Google Drive Direct Links`** → generic hosts: `clicknupload.cam`,
  `ddownload.com`, `send.now`, `1cloudfile.com`, `megaup.net`, `frdl.io`, `gofile.io`,
  `vikingfile.com`, `dsvplay.com`, `vinovo.to`, `streamtape.to`, `uploadflix`, `datavaults.co`,
  `voe.sx`, `1fichier.com`, `multiup.io`. Mostly a waste of time on this release: the
  1cloudfile mirror answered *"File has been removed due to inactivity"*, the vikingfile
  mirror `404 File not found`, `frdl` `404`, `uploadhub.dad` no longer even resolves DNS,
  `megaup` resets the TLS handshake, and `gofile` returns `401{"status":"error-token"}`
  without an account token.
- **`1080P WEB-DL LINK`** (a *different* howblogs id) → the **HubCloud family**:
  `hubcloud.ist|hubcloud.mov/drive/<id>`, `hubdrive.pics|tips/file/<id>`,
  `gdflix.dev|vip/file/<fid>`, `new3.filepress.wiki/file/<id>`.

Resolve from the HubCloud-family board. Both TLDs seen here are new and are matched by
the existing regexes in `scripts/hubcloud.py` (`hubcloud.ist`, `hubdrive.pics`).

### HubCloud on this site is usually expired

`hubcloud.ist/drive/vmr1rc3mf7gmg21` → `302` to `hubcloud.mov/drive/` (same id), page
shows the real filename and `File Size 2.31 GB` and a `gamerxyt.com/hubcloud.php?…&token=`
link — but that generate page answers **`Token Expired`** and contains no
`r2.cloudflarestorage.com` URL. Same for `hubdrive.pics/file/4146628801`. This is the
familiar "the drive link's signature is past its life" state from `SOURCES.md`; on this
site it is the norm rather than the exception because the boards are old. GDFlix answered
**5/5** releases tested, so it is tried first in the module.

## Byte verification

GDFlix streams and ignores `Range`, so `gdflix.probe()` reads a couple of MiB and hangs up:

| release | read | total | container | speed (laptop) |
|---|---|---|---|---|
| Bhootam Bhayyam (2026) 1080p | 2,112,656 B | 3,275,300,985 (3.05 GiB; label `[3GB]` ✓) | matroska | 0.5 MiB/s |
| Bicharo Bachelor (2026) 1080p | 2,112,663 B | 2,480,266,291 | matroska | 0.6 MiB/s |
| Keu Bole Biplobi (2026) 1080p | 2,112,646 B | 2,873,472,092 | matroska | 0.6 MiB/s |
| Meri Girlfriend Da Viyaah (2026) | 2,112,650 B | 1,832,306,159 | matroska | 0.7 MiB/s |
| Doosra (2026) HDTC | 2,112,682 B | 294,489,920 | matroska | 0.3 MiB/s |

Plus the long-form check: *Wrong No. 2 (2019)* via `gdflix.dev/file/QueapejMdbOtI49` —
4,194,304 B read, matroska, `total=7,945,969,645`, 1.2 MiB/s.
All minted on `new11.gdflix.io`; magic `1a45dfa3` (Matroska) throughout.
Laptop figures.

## Blockers

- No blocker for the **HubCloud-family** path — GDFlix is enough.
- Blocked sub-paths, recorded so nobody re-tries them: `megaup.net` (TLS reset /
  JS token), `gofile.io` (`401 error-token`), `uploadhub.dad` (DNS gone),
  1cloudfile/vikingfile/frdl mirrors (removed/404). `filepress.wiki` is present but
  FilePress remains out of scope per `SOURCES.md`.

## Files

- `scripts/site_skymovies.py` — `search()` / `film_buttons()` / `board_links()` /
  `resolve()`, CLI. Reuses `scripts/gdflix.py` and `scripts/hubcloud.py` unchanged.
  Handles the single-quoted hrefs and the trailing `\r` inside them.

```bash
./.venv/bin/python scripts/site_skymovies.py search  "bhootam bhayyam"
./.venv/bin/python scripts/site_skymovies.py resolve "bhootam bhayyam" -q 1080p
```
