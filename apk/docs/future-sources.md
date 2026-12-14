# Future sources: F-Droid and APKMirror

Researched 2026-12-14. Neither source is implemented yet.

## F-Droid — ready to add when wanted

Official repo, fully open, no Cloudflare, no cookies, Range supported.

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
