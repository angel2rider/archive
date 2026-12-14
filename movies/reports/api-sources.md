# Programmable sources for "Thunderbolts 2025" (1080p)

Goal: find surfaces that return **structured records** (title, year, quality, size, magnet/torrent)
instead of HTML we must scrape. Probe date: 2026-12-12, from a residential connection.
All probes were metadata-only; nothing was downloaded.

## Verdicts at a glance

| source | surface | verdict | Thunderbolts 2025 hits | bytes obtainable | code to ship |
|---|---|---|---|---|---|
| **Knaben** | `POST https://api.knaben.org/v1` | **json-api** | 10 shown / 88 total | magnet per hit | ~40 lines |
| **YTS** | `GET https://{mirror}/api/v2/list_movies.json` | **json-api** | 8 movies, 1 exact match | `.torrent` file (23 KB, fetched OK) | ~30 lines |
| **apibay (TPB)** | `GET https://apibay.org/q.php` | **json-api** | 86 | info_hash → magnet | ~25 lines, least code |
| **BitSearch** | `GET https://bitsearch.to/api/v1/search` | **json-api** | 20 | infohash (+ magnetUrl) | ~30 lines |
| **nyaa** | `GET https://nyaa.si/?page=rss&q=` | **rss** | 0 (anime-only site) | `.torrent` link | not worth it |
| **animetosho** | `/search?q=…` | **scrape-only** | n/a | magnet in HTML | parse 175 KB HTML |
| **nibl** | `https://api.nibl.co.uk/nibl/...` | **dead here** | — | — | DNS fails (NXDOMAIN) |
| **SolidTorrents** | `https://solidtorrents.to/api/v1/search` | **dead here** | — | — | TLS reset by peer |
| **FMHY DDL sites** (76) | `/{host}/wp-json/wp/v2/search` | **json-api (catalogue only)** | e.g. MovieParadise: 3 | quick links go to RapidGator (premium) | ~20 lines, but no free bytes |
| a.111477.xyz | HTML autoindex | scrape (already done in `catalog.py`) | 9 releases | Range-able but CF-challenged | existing |

---

## 1. Knaben — aggregator JSON API (best all-round)

```bash
curl -s -X POST https://api.knaben.org/v1 \
  -H 'Content-Type: application/json' \
  -d '{"search_type":"100%","search_field":"title","query":"Thunderbolts 2025",
       "order_by":"seeders","order_direction":"desc","from":0,"size":10,
       "hide_unsafe":true,"hide_xxx":true}'
```

`200 application/json`, 18 KB, 88 exact-total hits. Trimmed record:

```json
{"total": {"relation": "eq", "value": 88},
 "hits": [{"title": "Thunderbolts.2025.Proper.1080p.WEB-DL.DDP5.1.x265-NeoNoir",
           "bytes": 2072321720, "tracker": "The Pirate Bay",
           "hash": "EA60FC2DE802…", "magnetUrl": "magnet:?xt=urn:btih:EA60FC2D…",
           "seeders": 51, "category": "Movies", "details": "…"}]}
```

Notes: `search_type` must be `100%`; a `score` value silently returns unrelated junk (I hit that
first — see "Pitfalls"). Gives size + seeders + hash + magnet, no title parsing needed.

**Cost:** small. One POST, dedupe by `hash`, sort by `seeders`.

## 2. YTS — the cleanest title/year/quality model

`yts.mx` **does not resolve** from here (DNS NXDOMAIN). `yts.lt` works:

```bash
curl -s 'https://yts.lt/api/v2/list_movies.json?query_term=Thunderbolts&limit=5'
```

Trimmed:

```json
{"data": {"movie_count": 8, "movies": [{
   "title_long": "Thunderbolts* (2025)", "year": 2025, "imdb_code": "tt20969586",
   "torrents": [{"quality": "1080p", "type": "bluray", "size": "2.34 GB", "seeds": 100,
                 "hash": "FB53F3D866DBAD5D34042C109880217567F2D5B2",
                 "url": "https://yts.pw/torrent/download/FB53F3D866…"}]}]}}
```

Better than the others because the *site* already gives `title`, `year`, `quality`, `type`,
human `size`, `seeds` — no regex over release names. Bonus: torrent file is directly fetchable:

```
GET https://yts.pw/torrent/download/FB53F3D866…  ->  200, application/octet-stream, 23 090 bytes,
bencode header 'd', name "Thunderbolts (2025) [HYBRID] [1080p] [BluRay] [5.1] [YTS.MX]"
```

**Cost:** small, plus a mirror list (`yts.mx`/`.lt`/`.am`/`.ag`/`.pw`) since the TLD rotates.

## 3. apibay — The Pirate Bay, minimal code

```bash
curl -s 'https://apibay.org/q.php?q=Thunderbolts+2025'
```

`200 application/json`, 25 KB, 86 records:

```json
[{"id": "…", "name": "Thunderbolts.2025.1080p.WEB.h264-ETHEL",
  "info_hash": "6CA49C0EFA0E7FBB50230D8EA5339F7923D6DDA9",
  "leechers": "53", "seeders": "…", "size": "10184305157", "category": "207", "num_files": "…"}]
```

Magnet is constructed locally: `magnet:?xt=urn:btih:<info_hash>`. No metadata endpoint, so it is
a two-step (search → magnet). Sizes are bytes, so size filtering is trivial.

**Cost:** smallest of all — one GET, build the magnet, done. Weakest on quality filtering
(scene names only, and TPB's catalogue is noisy).

## 4. BitSearch — bonus API, good seeders

```bash
curl -s 'https://bitsearch.to/api/v1/search?q=Thunderbolts%202025&sort=seeders'
```

`200 application/json`, 20 results, fields
`category, createdAt, downloads, genres, id, infohash, leechers, seeders, size, subCategory, title, updatedAt, verified`.

```json
{"success": true, "results": [
  {"title": "Thunderbolts (2025) 1080p SDRip x264 AC3 Re-Encoded [700MB]",
   "size": 651654130, "seeders": 3606, "infohash": "A85B2E36F00C950FF7DEA1D34D6A1EBE8C564E04"}]}
```

Note: `magnet=False` on the records — there is no magnet field, only `infohash`. Same one-line
magnet construction as apibay.

## 5. nyaa — healthy RSS, zero coverage

`GET https://nyaa.si/?page=rss&q=Thunderbolts&c=0_0&f=0` → `200 application/xml` but **0 items**
(380 B feed). Control query `q=frieren` returns **75 items** with `nyaa:size` and
`https://nyaa.si/download/<id>.torrent` links, so the feed itself is fine — nyaa simply has no
live-action content. **Verdict: rss works, irrelevant to movies.**

## 6. animetosho — no JSON surface

`?json=1`, `?api=1`, `?type=rss` all return the same 175 KB **`text/html`** page (identical byte
counts — parameters are ignored), and `/feed/rss?q=frieren` returns `403`. Magnets exist in the
HTML, so it is scrapeable, but that is the thing we are trying to avoid.
**Verdict: scrape-only. Skip.**

## 7. nibl — dead from here

`https://api.nibl.co.uk/nibl/batches?size=5` → **DNS NXDOMAIN** (`Could not resolve host`).
Their list entry `nibl.co.uk` also 404s on `wp-json`. Anime-only anyway.
**Verdict: dead (blocker: DNS), not worth revisiting for movies.**

## 8. FMHY list — DDL sites expose WordPress REST, bytes are gated

Swept all 76 domains for `https://{domain}/wp-json/wp/v2/search?search=Thunderbolts`:
19 answered with JSON, 5 with actual hits (`movieparadise.org` 3, `tfpdl.se` 3,
`kmmovies.shop`/`stagatv.com`/`moviesnipipay.me`/`naijavault.com`/`thenkiri.com` 1 each), the rest 0 hits,
403/404, or SSL errors (`pahe.ink`).

MovieParadise record — note the title already carries quality and size:

```json
{"id": 844367,
 "title": "Thunderbolts 2025 1080p BluRay TrueHD 7 1 Atmos 10bit H 265-iVy ~ 5.37 GB",
 "url": "https://movieparadise.org/thunderbolts-2025-1080p-bluray-…/", "type": "post"}
```

But clicking through to the post's links gives only premium file hosts:

```
https://rapidgator.net/file/f91916b29ea19065244ca9f9a2d92225/Bl0g.Thunderbolts.2025.1080p.BluRay.…
https://rapidgator.net/file/fbb39fc574718e9df881440ff70db8b5/Bl0g.Thunderbolts.2025.1080p.BluRay.…
```

So WP REST is a good **catalogue** (title + quality + size + permalink, ~20 lines of code) but
there is no free direct link at the end of it — the FMHY download list is DDL/RapidGator-style,
not direct HTTP. No site in the list offers an unauthenticated direct `.mkv` URL, so the
"Range: bytes=0-1023 → 206" check never even became applicable.

---

## Downloadability proof (no movie downloaded)

Magnet → metadata only, via aria2:

```bash
aria2c --bt-metadata-only=true --bt-save-metadata=true --bt-stop-timeout=75 \
  --enable-dht=true --dht-listen-port=6900 --listen-port=6901 \
  "magnet:?xt=urn:btih:A971E16092AC89972E4E6CF2BF75E83AEEE48AB2&tr=udp://tracker.opentrackr.org:1337/announce&…"
```

Result: `OK [MEMORY][METADATA] a971e160…torrent`, **6 787 bytes on disk**, listing:

```
idx|path/length
  1|…/Subs/English.srt                                      2.3KiB
  3|…/Thunderbolts.2025.1080p.WEBRip.x264.AAC5.1-LAMA.mp4    2.3GiB (2,530,795,670)
Total Length: 2.3GiB (2,530,953,344)
```

That matches the indexer's stated `size` (2 530 953 344) exactly, so hash → real release is
confirmed end to end. A bare magnet (no `&tr=` trackers) produced **no** metadata in 60 s here;
with public trackers it resolved. Always append trackers.

## Pitfalls worth remembering

- **Knaben `search_type`**: `"score"` returns unrelated results (I got antivirus software for a
  Thunderbolts query); use `"100%"` for exact-term search.
- **YTS TLD rotation**: `yts.mx` NXDOMAINs; probe `.lt`/`.am`/`.ag`/`.pw` and cache whichever works.
- **Anime trackers are a dead end for live-action**: nyaa/animetosho/nibl add code for zero hits.
- **DDL list ≠ direct bytes**: WP REST gives a clean catalogue, but every link lands on a
  premium host; treat those 76 sites as metadata only.
- **Magnet metadata needs trackers**; `api.knaben.org` and `apibay.org` hand out naked hashes.

## Ranked shortlist (least code for title+year+1080p matching)

1. **YTS** — `GET https://yts.lt/api/v2/list_movies.json?query_term=<title>&limit=10`
   structured `title_long`/`year`/`quality`/`size`/`seeds`, direct `.torrent`.
   Match logic is `year == target and quality == "1080p"`, no string surgery.
2. **Knaben** — `POST https://api.knaben.org/v1` with `search_type:"100%"`.
   One endpoint covers several trackers, returns `bytes`/`seeders`/`magnetUrl`; needs a regex only
   to pull `1080p` out of the title.
3. **apibay** — `GET https://apibay.org/q.php?q=<title>+<year>`.
   Fewest lines of the three, `info_hash` + `size` in bytes; magnet built locally.

(BitSearch is a reasonable 4th if we want seeder counts without Knaben's POST body.)
