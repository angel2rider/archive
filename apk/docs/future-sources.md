# Future sources: survey

Researched 2026-12-14. F-Droid is not implemented yet; 5play and
androeed were added to the archiver the same day (see
[apk-sites-chain.md](apk-sites-chain.md) and `apk/scripts/modsdl.py`).
F-Droid itself was added on 2026-12-15 (see the note in its section).

## F-Droid — implemented 2026-12-15

Official repo, fully open, no Cloudflare, no cookies, Range supported.
Implemented in `apk/scripts/apkarchive.py` (`discover_fdroid` /
`resolve_fdroid`, 6 lanes): one sitemap fetch seeds all 5,145 packages,
the v1 API resolves the suggested version, and the APK comes straight from
`f-droid.org/repo/`. The notes below are the original survey.

- **Robots**: `https://f-droid.org/robots.txt` allows `User-agent: *`
  (only named AI/training crawlers such as `ClaudeBot`, `GPTBot`,
  `CCBot` are disallowed). No crawl-delay for `*`.
- **Discovery without the huge index**: `https://f-droid.org/sitemap.xml`
  (~497 KB) lists every package page. Parse
  `https://f-droid.org/packages/<pkg>/`; on 2026-12-14 that yielded
  **5,146 unique packages**.
- **Resolve latest version**:
  `https://f-droid.org/api/v1/packages/<pkg>` →
  `suggestedVersionCode` (fallback: `max(packages[].versionCode)`) →
  `https://f-droid.org/repo/<pkg>_<versionCode>.apk`.
  Package names are case-sensitive (e.g. `InfinityLoop1309.NewPipeEnhanced`,
  `S.N.A.K.E`); the filename repeats the package name exactly.
- **Verified**: APK replies `200`, `Accept-Ranges: bytes`, Range request
  returns `206`. No Referer, token or cookie needed.
- **Size**: 20-package random sample gave 13.9 MB average / 6.0 MB median.
  Projected **~67 GiB** for the latest version of all 5,146 packages.
  Old versions exist in the repo but the API points only at the suggested one.
- **Optional integrity**: `index-v2.json` is 78 MB (or `index-v1.jar`
  19 MB) and carries SHA-256 per version. Not needed for sitemap + API
  resolution; the existing downloader already hashes every file.

### Implementation sketch

1. Add `fdroid` to `ALL_SOURCES` and `SOURCE_LIMITS` (4 lanes, like
   apkvision/liteapks).
2. `discover_fdroid()`: fetch the sitemap once, return
   `{source, slug: pkg, url: https://f-droid.org/packages/<pkg>/}`.
   `discover_pages` is irrelevant; the sitemap is complete.
3. `resolve_fdroid()`: API call → suggested version → return one file with
   label `v<versionName>.apk`, so the asset becomes
   `fdroid/YYYY-MM/<pkg>__v<versionName>.apk`.
4. Test with `--only` on 10–20 packages in CI before draining the queue.
5. Decide scope before queueing all 5,146 rows (~67 GiB in the bucket).

## APKMirror — do not scrape

- Plain requests get a Cloudflare managed challenge; `curl_cffi` with
  Chrome impersonation worked from a residential IP, but runner egress is
  likely to be challenged.
- The real file endpoint is
  `/wp-content/themes/APKMirror/download.php`, and
  `https://www.apkmirror.com/robots.txt` **explicitly disallows it**:
  `Disallow: /wp-content/themes/APKMirror/download.php`.
- Robots also sets `Crawl-delay: 3` for `*` and blocks AI crawler UAs.
- Every download needs a chain of `downloadButton → /download/?key=… →
  download.php?id=…&key=…`, with ad/interstitial scripts in between.
- Verdict: skip. Revisit only with an official API/permission, not scraping.

## FMHY "Modded APKs" sweep (2026-12-14)

Checked every site linked from `fmhy.net/mobile#modded-apks`.
Verdict key: **add** = plain HTTP, no cookies, direct APK + Range;
**brittle** = needs JS/countdown/nonce; **out** = robots or CF blocks it.

### Implemented

Both were wired on 2026-12-14 after a CI dry run, an upload test
(4 files, 449.6 MB) and a catalog seed. Current scope:

- **5play** — apps section only (`/en/android/apps/`); the games section is
  deliberately not discovered. 891 apps seeded with a 45-page discovery run.
- **androeed** — newest 500 (first 500 entries of `sitemap-apps-1.xml`,
  250 per `--discover-pages` unit). The full catalog stays out of scope.

#### 5play.org

- **Robots**: `/robots.txt` returns 404 → no restrictions.
- **Discovery**: category pagination works —
  `/en/android/apps/page/N/` (45 pages × 24 ≈ 1,080 apps) and
  `/en/android/games/page/N/` (786 pages × 36 ≈ 28,300 games).
- **Chain**: app page → `/en/download/<id>-<slug>.html` → the file href is
  already in the HTML (visually behind a countdown gate, but not JS-gated).
  Two forms seen:
  - presigned R2: `https://<hash>.r2.cloudflarestorage.com/5play/files/<yyyy-mm>/<file>.apk?X-Amz-...`
  - disk: `https://s1.5playdisk.com/<hash>:<YYYYMMDDHH>/files/<file>.apk`
- **Verified**: `GET Range: bytes=0-1023` → `206`, `application/vnd.android.package-archive`;
  Minecraft mod file is 926,763,471 B. No Referer/cookie needed.
- **Notes**: the 5playdisk token embeds an hour stamp, so download right after
  resolving. Catalog is mostly games; apps-only is the cheaper scope.

#### androeed.io

- **Robots**: `User-agent: *` disallows only `/login/`, `/pm/`, `/user/`,
  `/search`, `/favorites`, `/lite`. Download paths are allowed.
- **Discovery**: `https://androeed.io/sitemap.xml` →
  `sitemap-apps-1.xml` (19,988) + `sitemap-apps-2.xml` (2,145)
  = **22,133 app URLs**.
- **Chain**: app page → `/download?id=<code>` → plain
  `https://p.androeed.io/dl?t=<base64>`; the token decodes to
  `https://dl.androeed.io/files/<date>/<file>.apk|<expiry>|<sig>`.
- **Verified**: p.androeed.io returns `200`,
  `application/vnd.android.package-archive`, `Accept-Ranges: bytes`,
  `Range` → `206`. No cookie/referer.
- **Size warning**: 3 samples were 1,051.8 MB, 239.5 MB and one empty
  content-range; average ≈ 430 MB → **~8.9 TB** for the full catalog.
  Needs a strict cap or "newest N" policy.

### Brittle (possible, not worth it yet)

- **apksum.com** — robots allows pages but disallows `/ajax` and `/data`;
  the download is a JS form submit plus a forced ad popup (`otieu.com`).
- **9mod.com** — download step uses a countdown, base64 `encodedFileData`,
  `admin-ajax.php` nonce and a Cloudflare script. Browser-grade fragility.
- **apk4free.net** — robots wide open, but the page has no download href at
  all (JS-driven); would need a real browser.
- **androidoyun.club** — robots open, 500+ sitemap chunks, but the sampled
  posts carry no direct file link. Needs more digging.

### Out

| Site | Reason |
| --- | --- |
| apkmirror.com | robots disallows `/wp-content/themes/APKMirror/download.php`; Cloudflare |
| rexdl.com | Cloudflare "Just a moment" 403 |
| farsroid.com | "Bot Verification" interstitial (1.7 KB page) |
| apkpure.com, apkfab.com | Cloudflare 403, incl. robots |
| apkcombo.com, android-zone.ws | Cloudflare 403 |
| nsaneforums.com | robots `Disallow: /` + Cloudflare |
| pdalife.com | robots disallows `/api/getapp/` (the download endpoint) |
| a2zapk.io | robots disallows `/dlpage/r.php`, `/dl/count.php`, `/r/` |
| uptodown.com | robots disallows `/dwn/*` and `/dw*` |
| apkbomb.com | robots disallows `*/download/*` (the actual file URL) |
| sbenny.com | account required; no direct links in HTML |
| mobilism, 4pda, platinmods, androidrepublic, release-apk | forums, login |

### Recommendation

Only **5play** and **androeed** matched the current pipeline (plain GETs,
no cookies, Range, robots-clean). Both catalogs are enormous, so queueing
everything is not realistic: at 40 GiB/run androeed alone is ~220 runs.
Pick one and seed it with a bounded slice (apps-only for 5play; newest N
for androeed) before deciding on a full drain.
