# FilePress chain — every hop, measured

Target: `695d2e5c7587707fbfcad656`
= `Thunderbolts 2025 Hindi ORG Dual Audio www.ExtraFlix.pw 480p BluRay x264 MSubs.mkv`,
535,998,436 bytes, `video/x-matroska`.
Hosts `new2.filepress.baby` and `new5.filepress.lat` are the same deployment and answer
identically. All requests below are `curl_cffi` with `impersonate="chrome"`.

## Hop 1 — metadata (works)

```
GET https://new5.filepress.lat/api/file/get/695d2e5c7587707fbfcad656
200  978 B (JSON)
{"status":true,"statusCode":200,"statusText":"ok","data":{
  "_id":"695d2e5c7587707fbfcad656","name":"Thunderbolts … .mkv","size":"535998436",
  "category":"VIDEO","mimeType":"video/x-matroska",
  "hasVideo":false,"isVideoReady":false,"alternativeSource":[],   <-- no mirrors offered
  "images":["https://imf.bhfastdrive.com/21/695d2e85ca4479b659410404/22f1f6a5….mkv.jpg", …],
  "videoFileDetails":{"fileFormat":"Matroska","duration":7610.624,"audioLangList":["hi","en"], …}}}
```

Note `alternativeSource: []` — this file exposes no mirror list, so there is no
"second source" shortcut anywhere in the metadata.

## Hop 2 — mint a downloadId (works, with one undocumented requirement)

```
POST https://new5.filepress.lat/api/file/downlaod/          <-- their typo, not ours
Content-Type: application/json
Referer: https://new5.filepress.lat/file/695d2e5c7587707fbfcad656
Origin:  https://new5.filepress.lat
{"id":"695d2e5c7587707fbfcad656","method":"indexDownlaod","captchaValue":null}

200  {"status":true,"statusCode":200,"statusText":"Ok","data":"6b1d830fa0bf5b5cf4d5b817"}
```

Two details cost time here and are worth recording:

* `captchaValue` must be **`null`**, not `""` and not omitted.
* the **`Referer` on the file page is mandatory**. Without it the same body returns
  `200 {"status":false,"statusCode":500,"error":"Internal Server Error"}`.

## Hop 3 — the confirm page (returns the SPA shell, as you found)

```
GET https://new5.filepress.lat/download/Thunderbolts%202025%20…%20MSubs.mkv?d=<downloadId>&m=indexDownlaod
200  text/html  ~1.5 kB   -> index.html, no file bytes
```

That route is React's `ConfirmDownload`. Reading the bundle
(`/assets/index-D7Ty4rhA.js`, 3,081,001 B) the component does this on confirm:

```js
const Ds = await requestFinalDownload({ id: se /* = the downloadId prop */,
                                        method: ie.key /* "indexDownlaod" */,
                                        captchaValue: Jt /* verification token or null */ });
if (!Ds.status) { … show error … }
window.location.href = ks;   // ks = the URL the server returns
```

and `requestFinalDownload` posts to `/file/downlaod/` with `{id, method, captchaValue}`
plus `...externalReferrer()`, which is `{referrer: document.referrer}` only when the
referrer string is non-empty. So the whole final hop is one POST.

## Hop 4 — the POST the page makes (this is the answer you were missing)

```
POST https://new5.filepress.lat/api/file/downlaod/
Referer: https://new5.filepress.lat/download/…?d=<downloadId>&m=indexDownlaod
{"id":"<downloadId>","method":"indexDownlaod","captchaValue":null}

200  {"status":false,"statusCode":400,"statusText":"Unknown Error",
      "data":"Unknown Error","err":"INDEX_CLONE_FAILED"}
```

**The `id` is the downloadId, not the file id.** That is the one non-obvious fact.
It is a real, well-formed server response — and it is a refusal, not a URL.

Tried and rejected, all reproducing `INDEX_CLONE_FAILED`:

* `asJob: true`, `poll: true`, both together
* a full Chrome UA, `Content-Type`, `Origin`, matching `Referer`
* fresh downloadId minted immediately before each attempt
* the sibling methods `indexDummyDownlaod` / `publicDownlaod` → `METHOD_NOT_FOUND`
* `privateDownlaod` → `USER_NOT_FOUND`, `publicUserDownlaod` → `LOGIN_REQUIRED`
* `gpixelFastDownload` → `FAST_UNAVAILABLE`, `gpDirectDownlaod` → empty refusal

"index clone" means the server copies the file into a Google Drive identity. An
anonymous client has none, so the clone fails before any link exists. The confirm page
itself offers a `Login` button, consistent with that.

## The two routes that would work, and what gates them

Both need **Cloudflare Turnstile**, sitekey `0x4AAAAAAFryXkBGtj-hJ--N`, mode `managed`,
action `r2_download`, `cData` = attempt id.

**R2 route** (this is the storage-style route you hypothesised — it does exist):

```
POST /api/downloads/attempts  {"fileId":"…","method":"cloudR2Downlaod","idempotencyKey":"<uuid4>"}
200 {"data":{"kind":"CHALLENGE","attemptId":"88cd5140f402bb041c250f4c533f5636",
             "state":"CHALLENGE_PENDING","challenge":{"siteKey":"0x4AAAAAAFryXkBGtj-hJ--N",
             "mode":"managed","action":"r2_download","cData":"88cd5140…"}}}
POST /api/downloads/attempts/<attemptId>/challenge   {"token":"<turnstile token>"}
POST /api/downloads/attempts/<attemptId>/link        {}            -> readMintResult → downloadUrl
GET  /api/downloads/attempts/<attemptId>                      -> poll stage
```

The minted `downloadUrl` is what you would Range-test. It is never reachable without a
Turnstile token, and no amount of header work substitutes for one.

**DotFlix route:**

```
POST /api/file/downlaod/ {"id":"<fileId>","method":"dotFlixDownlaod","captchaValue":null}
200 {"data":"https://new3.dotflix.shop/share/03e8a67a…"}      <-- plain share page, no captcha
GET  that URL -> 200, 18 kB HTML "DOTFLIX - Download", which calls
POST https://dt2.dotflix.website/api/extract-download
     {"sharingCode":"ff396d84…","filepressProof":<from location.hash>}
403 {"success":false,"error":"Complete the security verification on the share page."}
```

The share page's own JS reads `new URLSearchParams(location.hash.slice(1)).get('proof')`,
so the proof is minted client-side after a verification step; without it the extract
call is always 403. A fresh sharingCode is returned per call, and an unverified one
eventually serves `DOTFLIX - Link Not Found` (404).

## Environment finding that limits any browser-based attempt

In this sandbox Chrome pages are force-closed after roughly 25–30 s **even on
`https://example.com`**:

```
alive 4/8/12/…/24 s   died 28 TargetClosedError  conn= True
```

So the tab closing you may have seen on the FilePress page is not (only) an
anti-automation script — the harness itself reaps pages. Any design that needs a
20–60 s interactive page (Turnstile waits, proof minting) is unreliable here and should
run somewhere that keeps a page alive.

## Where that leaves the module

`movies/scripts/filepress.py`:

* `file_meta(file_id)` — verified working, returns the JSON above.
* `mint_download_id(file_id, method="indexDownlaod")` — verified working, returns the
  24-hex id (with the `captchaValue: null` + `Referer` requirements baked in).
* `finish_download(download_id, method)` — performs Hop 4 and returns the refusal payload.
* `direct_url(file_id)` — raises `NotImplementedError` and carries this evidence in its
  docstring. No anonymous direct URL exists; the missing ingredient is a Turnstile token
  or a Google Drive session, not an HTTP endpoint.
* `probe(url)` — Range util (`bytes=0-3145727`) that classifies matroska / mp4 / html so
  any future candidate URL can be checked for real bytes in one call.

Total bytes transferred while testing: a few hundred kB of JSON/HTML. The 511 MB file was
never downloaded, and no torrent was touched.
