# nfmirror (`tv.imgcdn.kim/newtv`) — a Netflix-mirror JSON/HLS backend whose video is a stub

Verdict: **PARTIAL — the chain works headlessly, but there is only ONE video asset on the
whole CDN, so it cannot serve the catalogue.** Audio and subtitles *are* real and
per-title; the video track is a 10-minute decoy shared by every id.

The registry entry `https://tv.imgcdn.kim/newtv` is a **404/403 to a human and to curl** —
see §1 — but it is a live API once you find the endpoint names. Nothing here needed a
browser.

## 1. Getting in (this is the part that looks impossible)

```
GET https://tv.imgcdn.kim/newtv/                403  303 B  "Apache Server at tv.imgcdn.kim …"
                                                    You don't have permission to access this resource.
GET https://tv.imgcdn.kim/newtv/index.html      404  300 B  Not Found
GET https://tv.imgcdn.kim/newtv/index.php       404   16 B  File not found.        <-- PHP app answered
```

The directory 403 is *only* Apache directory-index denial; the document root is a PHP
app. Not UA-gated (curl/VLC/Lavf/Mozilla all 403), not Cloudflare-challenge (a CF ray is
present but nothing is challenged). BF-fuzzing `.php` names found the surface:

| endpoint | status | what |
|---|---|---|
| `/newtv/search.php?s=<query>` | 200 | title search, JSON |
| `/newtv/search.php` (no `s`) | 200 | "Top Searches", 20 ids |
| `/newtv/player.php?id=<nflxId>` | 200 | `video_link` = the `.m3u8` |
| `/newtv/main.php` | 200 | 29 home rails, **bulk id lists** |
| `/newtv/ott.php` | 200 | providers `nf`, `pv`, `hs` |
| `/newtv/config.php` | 200 | empty |
| `/newtv/episodes.php` | 200 | `Missing OTT Value` (param name never guessed) |

Every JSON response carries `"img_referer": "https://net89.cc"` — **that is the Referer
everything downstream wants**. Send `Referer: https://net89.cc/` (or the bare origin) on
every hop and it all works cold: no cookie, no token, no user token
(`"usertoken": "none"`, `"status": "otp"`).

## 2. Chain, hop by hop

```
GET https://tv.imgcdn.kim/newtv/main.php                      200  9,086 B  JSON, 29 rails x 20 ids
GET https://tv.imgcdn.kim/newtv/search.php?s=alpha            200  4 hits, each {"id","t"}
GET https://tv.imgcdn.kim/newtv/player.php?id=81446288        200  {"video_link":".../hls/nf/81446288.m3u8",
                                                                     "title":"From","ep":"2022","ep_title":"MOVIE"}
GET https://tv.imgcdn.kim/newtv/hls/nf/81446288.m3u8          200  701 B  master playlist   (Referer required: without it 404)
GET https://s0022.freecdn4.top/s21.freecdn4.top/files/220884/1080p/1080p.m3u8?in=unknown::ni::t
                                                              200  1,961 B variant: 60 x .jpg segments, EXT-X-ENDLIST
GET .../files/220884/1080p/2560_000.jpg                       200  6,501,040 B   <-- real MPEG-TS
```

The `?in=unknown::ni::t` query is decorative — it can be sent verbatim.

## 3. The killer finding: one asset for the whole site

The video URL is `files/220884/{1080p,720p,480p}/…` for **every** title. Sampled 20 ids
across the rails: all 20 masters resolve to the same `files/220884/` URL set
(md5 of the stream URLs `716297918c5c` for all 20). And the tree is exactly one asset:

```
files/220884/1080p/1080p.m3u8   200
files/220883/… 220885/… 220886/… 220880/… 220900/… 221000/… 1000/… 100/… 1/…   404
files/<netflixId>/1080p/1080p.m3u8   (for 3 sampled ids)                       404
```

So `player.php` mints a *per-id playlist* that is a template with the one surviving
video asset hardcoded. `player.php` will happily mint a `video_link` for ids that do not
exist at all (`12345678`, `80000000` → `200` with a link). The playlist is **600 s even
when `#EXT-X-ENDLIST` is set**, so it is not a sliding window: 60 segments × 10 s = 10:00,
and `2560_0060.jpg` onward is `404`. You get the first ten minutes of one clip, for every
"title".

**The ladder is fake too.** All three variants are byte-identical:

| labelled | actual |
|---|---|
| 1080p | `2560_000.jpg`, 6,501,040 B, md5 `24415a19e5428a049769847f725210bc` |
| 720p | same segment, same 6,501,040 B, **same md5** |
| 480p | same segment, same 6,501,040 B, **same md5** |

The master advertises `RESOLUTION=1920x1080`; ffprobe on the segment says **1280x720**.

## 4. Byte verification

Fetched two consecutive segments in full (legitimate: 2 segments, not a film), then
ffprobe:

```
seg0.ts  6,501,040 B   seg1.ts  3,259,544 B
ffprobe: format_name=mpegts, 1 stream: h264 1280x720, duration 16.67 s, bit_rate 3,120,499
streams: index=0 codec_type=video ONLY   ->  no audio stream in the TS at all
```

- Magic: `47 40 11 10` — 0x47 sync, and the 188-byte cadence holds for every packet in
  1 MiB (5,577/5,577 packets). `FFmpeg` encoder tag present in the SDT.
- PID histogram over 2 MiB: `{256: 11152}` — **100 % of packets are one PID**. There is no
  audio and no second video in the segment.
- The segments are named `.jpg` and served as `content-type: image/jpeg`. Both are lies;
  the bytes are MPEG-TS. Range is honoured (`206`).
- Speed: 2 segments (9.75 MiB) in 5.4 s in parallel = **~1.8 MiB/s** on this laptop
  (single-stream, laptop figure; runners will be much faster).

An all-titles check: 5 ids sampled, every 1080p playlist `60 segs / 600 s / ENDLIST=True`.

## 5. Audio and subtitles — these ARE real and per-title

This is the one genuinely useful thing here. The master playlists declare per-title,
per-language renditions:

```
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aac",LANGUAGE="hin",NAME="1. Hindi",URI="https://freecdn210.top/s22.makhi23.top/files/83072510/a/0/0.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,…,LANGUAGE="kan",NAME="2. Kannada", … /a/1/1.m3u8
                                     …,LANGUAGE="mal",NAME="3. Malayalam", … /a/2/2.m3u8
                                     …,LANGUAGE="tam",NAME="4. Tamil",  … /a/3/3.m3u8
                                     …,LANGUAGE="tel",NAME="5. Telugu", … /a/4/4.m3u8
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="English",URI="https://subscdn.top/subs/83072510/en.m3u8"
```

- **Audio: full length.** `83072510` a/0 → 1,755 segments × 5 s = **8,772 s (146 min)**,
  `#EXT-X-ENDLIST`. Segments are `.js`-named MPEG-TS (magic `47401110…`, one PID, FFmpeg
  tag), `content-type: text/javascript` (another lie). Per-title: `82193859` → 1,726 segs
  / 8,629 s, `81656709` → 887 segs / 8,862 s, different segment md5s.
- **Subtitles: full length, real WebVTT.** `https://subscdn.top/subs/<id>/en.m3u8` is a
  one-line playlist (`#EXTINF:99999.0,` → `en.vtt`); the `.vtt` is 148,953 B of
  `WEBVTT` with real cues (`00:00:52.792 --> 00:00:56.708`), `content-type: text/vtt`.
  Different per title. Extra languages appear when they exist (`hi`, `te.[CC]`).
- The audio/subs trees are keyed by the **Netflix id** and live on other hosts
  (`freecdn210.top/s22.makhi23.top`, `s20.freecdn1.top`, `subscdn.top`), and those paths
  **do not** have a video sibling: `files/<id>/{v,1080p,720p}/…` all 404 or answer
  `<h1>Wrong Files Found.</h1>`.

So the mirror is currently a **full-length multi-language audio + subtitle archive with a
ten-minute video stub attached**. Playable-but-silent video plus orphaned audio is not a
film.

## 6. Catalogue and search

| question | answer |
|---|---|
| search endpoint | `GET /newtv/search.php?s=<query>` — **no token**, `s` is the only name that works (`q`, `s`, `search`, `keyword`, `title`, `t`, `query`, `name` all silently fall back to "Top Searches") |
| search result shape | `{"head":"Movies & TV","searchResult":[{"id":"82023350","t":"Alpha"},…]}` — only 4 hits for "alpha", so it is exact-ish and short |
| enumerable catalogue | **yes, bulk**: `/newtv/main.php` → `post[29]` rails, each `{"ids":"a,b,c,…","cate":"…","row":"h"}`, 20 ids per rail. 560 id-slots, **389 unique ids** + 3 slider ids. Rails are Netflix's own rows (`Top 10 Movies in Netflix Today`, `Made in India`, `South Indian Cinema`, `Only on Netflix`, …). |
| pagination | none found; rails are a fixed feed. No `page`/`offset` on `main.php`, `search.php`. |
| sitemap / JSON index | none; the app has no sitemap |
| id space | ids are genuine 8-digit Netflix video ids, and `player.php` does **not** validate them (any id returns a link), so the id space is *open* but the asset space is exactly one file |
| DRM | **none**: no `#EXT-X-KEY`, no `SAMPLE-AES`, no widevine/playready anywhere in master or variant playlists |
| token / signing | **none** — only `Referer: https://net89.cc/`; no expiry observed across ~30 min of probing |

## 7. Verdict and blocker, verbatim

`PARTIAL`. The HTTP path is clean and fully headless — if the operator ever fixes the
video template this becomes a strong source (full-length streaming mirror, no DRM, no
token, bulk enumerable rails). Today it cannot supply a film, and the exact reason is:

> The playlist for every id points at the single asset `files/220884/…` (verified for 20
> ids: identical URL set, md5 `716297918c5c`), every neighbouring internal id returns
> `404 548 B`, and the playlist is capped at `#EXT-X-ENDLIST` after `60 segs / 600 s`, with
> segment 61+ returning `404 263 B` (`<!DOCTYPE HTML …` Apache 404). Segment content is
> H.264 1280x720 video only — PID histogram `{256: 11152}` of 11,152 packets — so the
> render is silent as well.

Working code for the parts that *do* work: `scripts/site_nfmirror.py`
(`search` / `rails` / `resolve` / `audio` / `subs`). All five commands were run against the
live host; `resolve` returns the ladder plus the real audio/subtitle renditions and is the
fastest way to re-check this verdict later.

**Operational note:** the `freecdn*`/`subscdn` hosts intermittently time out (one
`resolve` run died on `curl: (28) Connection timed out` at `s0022.freecdn4.top` and passed
on retry). Retry, and do not mistake it for the site dying.
