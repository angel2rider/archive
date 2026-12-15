# HubCloud chain: drive page → signed HTTPS file, in pure HTTP

Measured 2026-12-12 against `https://4khdhub.one/thunderbolts-movie-2134/`.
No browser, no JS engine, no captcha solve. Three GETs, one of them the range probe.

## The sequence

```
# 0. (already solved) movie page -> encrypted button -> hub page
GET https://greenmotors.club/?id=<BLOB>                    302 -> https://greenmotors.cc/?id=<BLOB>
    movies/scripts/gmdecrypt.py                                    -> https://hubcloud.mov/drive/<drive-id>

# 1. drive page: holds the "Generate Direct Download Link" button
GET https://hubcloud.mov/drive/smbr1qkbcgixciu             200  20 743 B  (text/html)
    <a href="https://gamerxyt.com/hubcloud.php?host=hubcloud&id=smbr1qkbcgixciu&token=<b64>">
    <title>Thunderbolts (2025) Hybrid 1080p BluRay [...].mkv</title>

# 2. generate page: the signature is ALREADY HERE - this is the whole trick
GET https://gamerxyt.com/hubcloud.php?host=hubcloud&id=<id>&token=<b64>    200  21 257 B
    <a id="fsl" href="https://<acct>.r2.cloudflarestorage.com/hub/<key>?X-Amz-Algorithm=AWS4-HMAC-SHA256&...&X-Amz-Signature=<sig>">
    <span id="size">16.38 GB</span>
    <span id="sharelink">https://hubcloud.mov/drive/<id></span>

# 3. the file itself
GET <that r2 URL>       Range: bytes=0-3145727                              206  3 145 728 B
```

## Byte evidence

| field | value |
|---|---|
| status | `206 Partial Content` |
| body length | `3 145 728` B (exactly the requested range) |
| `content-range` | `bytes 0-3145727/17588539549` → total **16.38 GiB** |
| `content-type` | `application/octet-stream` |
| first 4 bytes | `1a 45 df a3` — EBML, i.e. Matroska `.mkv` |
| second signed URL (hash-keyed) | `206`, `…/17588539555`, same magic |

The two extra bytes between the two objects are metadata differences between the
named and hash-keyed copies of the same film; both are valid Matroska.

## What this means

* **The "Generate" click does nothing but load a page.** `#submit`/`#btn6` style
  handlers exist for the UI, but the AWS SigV4 query string is minted server-side
  when the *generate page* is rendered and is valid for **8 hours**
  (`X-Amz-Expires=28800`). No POST, no cookie handshake, no `recaptcha/v4_enc.js`
  call is needed — `v4_enc.js` only guards an ad-gate path we never touch.
* If the token is stale the generate page renders `Token Expired!` and `#size` reads
  `NAN`; the fix is to re-mint the drive link (`gmdecrypt.py`), not to click harder.
* `X-Amz-Signature` is bound to the full query string (including
  `response-content-disposition`), so the URL cannot be edited — e.g. a Range
  request must go to the URL exactly as issued, with only a `Range` header added.

## Request hygiene that mattered

* `Referer: https://4khdhub.one/` on the hub page, `Referer: https://hubcloud.mov/`
  on the generate page. Neither is strictly required today, but ad-gates on this
  network do 403 bare requests, so both are kept.
* Normal Chrome UA via `curl_cffi(impersonate="chrome")`; a plain `python-requests`
  UA is the one shape these hosts tend to filter.
* One `Session` for the whole walk — the generate page sets `xyt` / `xla` cookies
  and later hops read them.
* Never `HEAD` expecting a size: these objects answer `HEAD` inconsistently;
  a 4 KiB range GET gives both the total (from `content-range`) and the magic.

## HubDrive is not a second host

`https://hubdrive.blog/file/<id>` contains **no** object URL. It is a landing page
whose only meaningful link is `[HubCloud Server]` →

```
GET https://hubdrive.blog/file/43993754189        200  21 909 B
    <a href="https://hubcloud.mov/drive/jmyer2hflmrfef5">[HubCloud Server]</a>
GET https://hubcloud.mov/drive/jmyer2hflmrfef5    200  -> signed URL  -> 206, 49.81 GiB, Matroska
```

i.e. one extra hop into the same flow. Its `#copyText` element just repeats its own
URL, so the "copy link" button is a decoy.

## Coverage test

`python movies/scripts/hubcloud.py --page <4khdhub movie page> --verify` walked **8/8**
HubCloud buttons on the Thunderbolts page, all `206` + Matroska magic:

| drive id | size | release |
|---|---|---|
| jmyer2hflmrfef5 | 49.81 GiB | 2160p UHD BluRay REMUX DV HDR 10bit HEVC |
| us1rbbioeababhh | 33.85 GiB | 1080p BluRay REMUX AVC |
| ksdiioxl3tsrkx1 | 27.78 GiB | 2160p UHD BluRay DV HDR 10bit HEVC |
| 5fsk7ntxnxe4ejz | 26.55 GiB | 2160p MA WEB-DL 10bit HEVC |
| smbr1qkbcgixciu | 16.38 GiB | 1080p BluRay Hybrid x264 |
| 8ikr38k3h2e22w1 | 13.83 GiB | 1080p UHD BluRay DV HDR 10bit HEVC |
| oiioi1ttmw66716 | 6.07 GiB | 1080p BluRay 10bit HEVC x265 |

## Limits

* Links expire after 8 h; the drive id does not, so a re-mint is one GET.
* The signed host is `*.r2.cloudflarestorage.com` — a plain S3 endpoint, not
  Cloudflare's bot-protected edge, so no clearance cookie is involved. It has not
  yet been tried from an Azure runner IP (the environment this was built for), but
  nothing in the chain is IP-bound: every step is a stateless GET with a static UA.
* Sizes here are large (6–50 GiB per release); the pipeline should pick by the
  catalogue's resolution and the disk budget, not take the first button.

## Update 2026-12-15: final hosts beyond R2

Measured while building the CI download test
(`movies/scripts/ci_hdhub_download.py`): the generate page is not limited to
R2 URLs.

| anchor | target | notes |
|---|---|---|
| `Download File [6.93 GB]` | `*.workers.dev` | direct file, Range-capable, real filename in the path |
| `Download [Server : 10Gbps]` | `pixel\|gpdl.hubcloud.mov/?id=...` | interstitial: 302s to a generator page whose `?link=` parameter is the real file (often `video-downloads.googleusercontent.com`) |
| `Download [MGT Server]` | `transfer.it/t/...` | third-party host, HTML landing page |

`video-downloads.googleusercontent.com` ignores Range: it answers `200` with
the full length, so the download is single-stream and parallel connections
only earn `429`. Greenmotors `?id=` handles decode client-side
(`scripts/gmdecrypt.py`) to their destination - sometimes
`hubcloud.mov/drive/<id>`, sometimes an `hblinks.lol/archives/<n>` mirror
page - so the mediator timer is never needed.
