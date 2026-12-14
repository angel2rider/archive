# Fibwatch — direct MKV from BunnyCDN behind a Referer check

Verdict: **WORKS** (no browser, no token, no JS). Registry domain `https://fibwatch.art`
is live. Working code: `scripts/site_fibwatch.py`.

This is a PlayTube-clone streaming site (PHP, `?link1=videos&page=…`), not a DDL site: it
does not link out to file hosts at all. Every `/watch/…` page carries one
`<source src="https://owerg.b-cdn.net/s3/upload/videos/<YYYY>/<MM>/[Fibwatch.Com]<Title>.<Res>.mkv">`
element. That is the whole chain — **one hop, plain HTTPS GET**.

## 1. Chain, hop by hop

```
GET https://fibwatch.art/                                         200  (300 KB, Cloudflare)
    plain curl -> 403 (cf bot check). curl_cffi impersonate="chrome" -> 200. No JS challenge.
GET https://fibwatch.art/search?keyword=alpha                      200  (192 KB) 20 results
GET https://fibwatch.art/watch/alpha-2026-hindi-netflix-web-dl-1080p_OOS98RS6R6DVGnt.html
                                                                  200  (249 KB)
    -> <source src="https://owerg.b-cdn.net/s3/upload/videos/2026/08/[Fibwatch.Com]Alpha.(2026).Hindi.1080P.mkv">
GET  that CDN URL       Referer: https://fibwatch.art/             200/206  video/x-matroska
GET  that CDN URL       no Referer                                 403  (empty body)
```

No m3u8, no mpd, no player-API hop, no cookie, no signature, no login. The only
requirement is `Referer: https://fibwatch.art/` (BunnyCDN hotlink protection).

## 2. Byte verification

| file | bytes read | magic | content-type | total | speed (laptop) |
|---|---|---|---|---|---|
| `[Fibwatch.Com]Alpha.(2026).Hindi.1080P.mkv` | 3,148,532 | `1a45dfa3a34286810142f781` (Matroska) | `video/x-matroska` | 3,050,990,445 (2.84 GiB) | 1.80 MiB/s |
| `[Fibwatch.Com]Panchayat.(2026).S05.Hindi.1080P.n.mkv` | 3,153,544 | `1a45dfa3a34286810142f781` (Matroska) | `video/x-matroska` | 5,651,498,389 (5.26 GiB) | 1.14 MiB/s |

Both fetched with `Range: bytes=0-4194303`, `stream=True`, break at ~3 MiB, `close()`.
Speed is a laptop figure (single stream, this machine's ~2 MiB/s class); a runner should
be far quicker. **Range is honoured** — `206` with `Content-Range: bytes 0-1023/3050990445`
— so resumable download works for the first time in this repo's sources; you do not have
to guard against whole-file streaming the way UHDMovies forces you to.

## 3. Container / streams

ffprobe on a 4-5 MiB header slice of each file (`Range`, so no full fetch) — the Matroska
header declares every track up front, so this is authoritative:

| file | video | audio | subtitles |
|---|---|---|---|
| `…Alpha.(2026).Hindi.1080P.mkv` | h264 **1920x804** | aac **6 ch (5.1)** | **subrip** (muxed) |
| `…Alpha.(2026).Hindi.720P.mkv` | h264 **1280x536** | aac 6 ch, `language=hin` | **subrip** (muxed) |

- Container is **Matroska** despite the `type="video/mp4"` attribute on the `<source>` tag.
  Trust the magic bytes, not the MIME hint.
- **These are complete films, not previews**: the 1080p header reports
  `duration=8433.493` s = **2 h 20 m**.
- Audio is **muxed** (single file, per-language filename tag: `Hindi`, `Dual`, `Bengali`),
  so there are no separate audio tracks to join.
- Subtitles are **muxed too** (SubRip stream, index 2) — there is no external `.vtt`/`.srt`
  endpoint and no `/subtitle` route. Nothing is missing from the file.
- The resolution labels are honest about *height* only for 16:9 content; these are 2.39:1
  letterboxed, hence 1920x804 and 1280x536.
- **No quality ladder, no HLS.** Each quality is a *separate watch page* with its own
  single file (`…-480p_<tok>.html`, `…-720p_<tok>.html`, `…-1080p_<tok>.html`). So you
  cannot switch variants on one URL — you search and pick a page. No `#EXT-X-KEY`, no
  DRM, nothing widevine/playready anywhere.

## 4. Catalogue and search

| question | answer |
|---|---|
| search endpoint | `GET https://fibwatch.art/search?keyword=<q>` — **no token**, no auth, works cold |
| search result cap | **20** results, hard. `&page=2` returns the *same* 20 (parameter accepted, ignored) |
| sitemap | none: `/sitemap.xml`, `/sitemap_index.xml` both 404. `robots.txt` 200 but only disallows `/search`, `/embed`, `/api`, `/admincp` |
| JSON index | none found; `?link1=videos&page=watch&id=<numeric>` 404s, `/watch/<numeric>` 404s, so the numeric `post_live_video_<id>` in the markup is not addressable |
| paged browse | `GET https://fibwatch.art/?link1=videos&page=category&id=<N>` → 20 items per category. `page_num=2/3/4` return the **identical 20** — there is no pagination |
| category ids | 1 Bangla, 3 Web Series, 4 Hindi, 5 Hindi Dubbed, 6 Tamil/Telugu, 7 Cartoon, 8 English, 9 Horror, 10 Malayalam, 11 Kannada, 12 Korean, 13 Marathi, 848 Russian, 849 Nepali, 850 China, 851 Urdu, 852 Bangla Dubbed, 853 Mix, 854 Tv-Show, 855 Natok, 856 Punjabi, 859 Anime Cartoon, other |

**Enumerability verdict: PARTIAL, search-driven.** The catalogue is *not* walkable —
roughly 20 items × 23 categories ≈ 460 reachable watch pages, newest-first, and nothing
older is addressable by any parameter tried (`page`, `page_num`, `?page=`, offset,
numeric id). Search returns 20 max per keyword. So the usable strategy is *title search
from `queue.db`*, not enumeration — the same shape as the aggregator, except the payoff is
a single muxed 1080p MKV instead of a multi-host puzzle.

Side note: `audio.fibwatch.com` is dead (`525`), `an.fibwatch.com` is a separate anime
site (200), `drama.pondit.xyz` is linked from the footer.

## 5. Media URL shape (for matching)

```
https://owerg.b-cdn.net/s3/upload/videos/<YYYY>/<MM>/[Fibwatch.Com]<Title>.<Lang>.<Res>.mkv
```
The path month is the *upload* month, not the release year, so it cannot be derived — it
must be read off the watch page. Filenames contain spaces, `[`, `(`, `)` — percent-encode
the basename (`quote(name, safe="")`) or the request 400s.
