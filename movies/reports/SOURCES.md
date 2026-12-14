# Sources: what is proven, and the exact chain for each

Last verified: 2026-12-12. Everything here was proven by fetching real video bytes,
not by reading code. Anything unproven is absent from this file.

The catalogue lives in `queue.db` (`movies` = 21,760 titles from the 111477 index).
`sites` are interchangeable *sources* for those titles; 111477 is only ever the catalogue.

## 1. HubCloud family - `scripts/hubcloud.py`

The workhorse. Three ways in, all ending at the same resolver:

| entry | how |
|---|---|
| `hblinks.lol` | WordPress mirror of the HubCloud catalogue. `/wp-json/wp/v2/posts` enumerates 39,569 releases; `/archives/<id>` carries `hubcloud.mov/drive/<id>` in plain HTML, so the cipher is skipped entirely. Newest 180 days only - older drive ids are expired server-side. |
| `4khdhub` | movie page -> `greenmotors.club/?id=<blob>` -> static cipher -> `hubcloud.mov/drive/<id>` |
| `multishows` | `hubcloud.one/drive/<id>` appears inline on ~20% of film pages |

Then: drive page -> `gamerxyt.com/hubcloud.php?host=…&id=…&token=…` -> **pre-signed
AWS SigV4 R2 URL**, `X-Amz-Expires` 5-8 h. Never edit a signed URL; only add `Range`.

Yield: 68% of index-matched films (hblinks), 53% of planned films (4khdhub).
Coverage of the catalogue by exact name+year: 18.4%.

## 2. GDFlix - `scripts/gdflix.py`

Was believed captcha-gated. It is not: the `action_token` parameter is accepted **empty**.

```
POST https://{host}/mfile/{fid}   action=instant&key=<40hex>&action_token=
     headers: Referer: https://{host}/file/{fid} , x-token: {host}
  -> {"error":false,"url":"https://video-downloads.googleusercontent.com/..."}
```

`gdlink.dev/file/<id>` is only a redirector - rewrite to `gdflix.dev/file/<id>` and it
lands on the live `newN.gdflix.io` host, so gdlink needs no scraper of its own.

**Critical**: the minted Google URL is bound to the IP + session that minted it. Minting
on the laptop and downloading on a runner gives `HTTP 400`. Mint inside the runner job -
`hub-gdflix.yml` does exactly that and returned `RESULT: VERIFIED`, 8.4-11 MiB/s.
(A URL also dies when that file's Google quota is exhausted; that shows up as 400 too.)

## 3. UHDMovies / MoviesMod family - `scripts/uhdmovies.py`

Hidden-form gate chain, walked by hand:

```
movie page -> <a href="...?sid=<b64>">   (only accept one preceded by a "[ NN.NN GB ]" line)
  -> en.thenaukriadda.in/?sid=...  POST _lp_http
  -> POST _lp_http2 / _lp_token / _lp_chain / _lp_hop_index
  -> GET ?lp_go=  ->  location.replace('...')
  -> driveseed.org/r -> /file/<fid> -> cdn.video-gen.xyz (302) -> video-seed.dev
  -> video-downloads.googleusercontent.com
```

Three requirements, all mandatory:
1. **No cookie jar, manual redirects.** The gate sets its key cookie from JS (`sc("lp-…",…)`);
   a normal session's jar silently breaks the chain.
2. **Pick files by filename, not link order** - description links precede real ones.
3. **`?sid=` is one-shot.** A replayed sid walks every hop and then answers
   `200 "Session expired"`. Re-fetch the movie page for a fresh sid every time.

Verified: 3,145,728 bytes, `video/mkv`, `1a45dfa3`, 49.8 GB remux. Range is ignored,
so probe by streaming and closing early.

## 4. Aggregator 691544349.xyz - `scripts/site_691544349.py`

Fans one request over **24 scrapers** (111477, 4khdhub, lightdl, fzmovies, multishows,
uhdmovies, moviesmod, pahe, hindmoviez, phonofilm, rlsxtvt, …) and streams NDJSON:

```
POST /scrape  accept: application/x-ndjson  x-defe-manual: 1
{"mode":"movie","title":"…","year":"…","tmdb_id":…,"imdb_id":"…"}
```

Catalogue is TMDB (`/m/<id>`, `/s/<id>`), so any film is reachable. ~12 s per film warm.

Front door is a **Cloudproxy** managed challenge (`cp_clearance`), not Cloudflare:
curl 403s, cookie replay is rejected, Playwright is detected and gets the IP banned for
~10 min. The only path is a genuinely un-automated Chrome launched with
`--remote-debugging-port` and no `--enable-automation`; it self-solves in ~15 s and CDP
attaches afterwards.

Direct hosts it surfaces: `dl11.sermoviedown.pw` (lightdl), `tattooin.ru`,
`fzmovies` `*.y9a8ua48mhss5ye.cyou`, `gdlink.dev` (-> GDFlix), `gofile.io`, `yandex`.

## 5. vcloud / nexdrive family - `scripts/vcloud.py` (new, 2026-12-13)

The stack behind vegamovies, rogmovies and most Vegamovies clones. It is **not**
HubCloud, so `hubcloud.py` does not apply, and it is simpler: the "generate" step is two
nested `atob()` calls with a static scheme (no ROT13, no per-session key).

```
film page -> 8x nexdrive.<tld>/genxfm<ID>/            (quality rungs)
  -> vcloud.<tld>/<slug>                              atob(atob('<BLOB>'))
  -> vcloud.<tld>/<slug>?token=<b64>                  signed object URL
  -> pub-<32hex>.r2.dev/<key>?token=<epoch>           (public bucket)
     |  <hex>.r2.cloudflarestorage.com/hub2/<name>?X-Amz-*   (SigV4, 3 h)
  -> Range 206, 1a45dfa3
```

Both signed shapes are live and both are handled; the SigV4 one is the more common.
The `?token=` on the `r2.dev` shape is a **unix-epoch expiry, not a signature**.
`scripts/vcloud.py` also carries the shared nexdrive-skin helpers `film_buttons()` and
`wp_search()`, so a new skin member costs ~30 lines (`site_rogmovies.py` is the model).
`resolve(url).as_dict()`; CLI with `--verify`.

| site | chain | module |
|---|---|---|
| **vegamovies** (`vegamoviez.cv`) | film -> nexdrive -> vcloud -> r2 | `site_vegamovies.py` |
| **rogmovies** | film -> nexdrive -> vcloud -> r2 | `site_rogmovies.py` |

**vegamovies domain trap**: `1vegamovies.shop` (the registry value) is a **decoy** static
page with no catalogue. The live site is behind its own redirect:
`GET https://1vegamovies.shop/?re=vg&t=2 -> 302 -> https://vegamoviez.cv/` (14,278
releases). `live_base()` discovers this at runtime.

**WordPress search is unreliable across this cluster** - check per host:
`/wp-json/wp/v2/search` returns **403** on both vegamoviez and rogmovies, and the REST
`?search=` param is **silently ignored** on vegamoviez (returns latest posts, no error).
vegamoviez has a Typesense proxy instead: `GET /ts-search.php?q=<q>` with
`Referer: /search.html`. rogmovies/buddy sites filter correctly via
`/wp-json/wp/v2/posts?search=`.

Also in this skin, **dudefilms** (`dflinks.cc` HubCloud mirror -> `hubcloud.py`, with
automatic GDFlix fallback when a drive id has expired) and **bollyflix**
(`dl.fastdlserver.site` 302 -> `gdflix.dev` -> `gdflix.py`, i.e. no new crypto at all).
**m4ufree is not a DDL source** - streaming-only, `NO_BROWSER_PATH`. **topmovies is
`DEAD`** (NXDOMAIN at the `.club` TLD; `.com` is a for-sale parking page).

## Runners

All downloads happen on GitHub Actions (`angel2rider/video-encodes`), never locally -
a runner does ~190 MiB/s aggregate across 10 slots, the laptop manages 2.4 MiB/s.
Payloads are deleted in an `always()` step and only reports are uploaded.

| workflow | purpose |
|---|---|
| `hub-fetch.yml` | probe or fetch an explicit list of signed URLs |
| `hub-mass.yml` | whole-file fetch driven by `chunks/batch*.txt` |
| `hub-gdflix.yml` | mint + fetch in the same job (required - see §2) |

## Domain rotation

`domains.json` is a live registry (25 sites) from `SaurabhKaperwan/Utils`. Several sites
written off as "dead" were only on rotated domains: hdhub4u is `new18.hdhub4u.cl`,
uhdmovies is `.ceo`, vegamovies is `1vegamovies.shop`, gdflix is `new11.gdflix.io`.
Check it before declaring any site dead.

## Excluded, with the reason

- **FilePress** - needs a Google identity; the documented bypass now returns 500 on the
  live host, so the domain has rotated past the published technique.
- **Torrents / P2P** - excluded by requirement.
- **Paid debrid, captcha services, accounts** - excluded by requirement.

---

# Headless expansion: 14 sites, no browser

Swept 2026-12-12/13 in four parallel passes. Every entry below was verified by reading
2-4 MiB of real video and checking the container magic. **No browser was launched for
any of it.** Laptop speeds are 0.4-2.2 MiB/s and are not representative of runners.

| site | live domain | chain | verified |
|---|---|---|---|
| vegamovies | vegamoviez.cv | `?re=vg&t=2` 302 -> nexdrive.beer -> vcloud.my `atob(atob)` -> signed R2 | 3.08 GiB, `1a45dfa3` |
| rogmovies | rogmovies.beauty | nexdrive -> vcloud.my -> R2 SigV4 | 947 MiB, `1a45dfa3` |
| bollyflix | new1.bollyflix.tours | `dl.fastdlserver.site` 302 -> gdflix | 1.33 GiB, `video/mkv` |
| dudefilms | dudefilms.tours | `dflinks.cc/archives/<id>` -> hubcloud | 2.91 GiB, `1a45dfa3` |
| moviesdrive | new6.moviesdrive.cyou | `/wp-json` -> `mdrive.lol/archive/<id>` -> hubcloud | 480p 520 MB, 720p 1.02 GB |
| moviesmod | moviesmod.free | sitemap -> `links.modpro.blog` -> `_lp_*` gate -> driveseed | 27 MB mp4 |
| hdhub4u | new18.hdhub4u.cl | Typesense proxy -> hubdrive -> hubcloud -> gamerxyt -> R2 | 4/4, 1.21-4.09 GiB |
| mlsbd | mlsbd.co | `/wp-json` -> savelinks.me -> gdflix | 3.55 GiB, `1a45dfa3` |
| zinkmovies | new3.zinkmovies.casa | `/file-dl/<hash>/` -> hubcloud.mov | 1080p 2.35 GiB, 2160p 19.4 GiB |
| skymovies | new6.skymovieshd.clinic | `search.php` -> howblogs board -> gdflix **first** | 3.05 GiB, `1a45dfa3` |
| toonstream | toonstream.us | JSON search -> `/api/access/ads/verify` -> filesforever -> workers CDN | 480p 133 MB, 720p 225 MB |
| movies4u | movies4u.one | nexdrive -> `fast-dl.one` -> google | 445 MB, `1a45dfa3` |
| fibwatch | fibwatch.art | `/watch/<slug>_<tok>.html` -> BunnyCDN + Referer | 3.05 GB, **Range 206** |
| lightdl | dl11/dl12/dl2-dl5.sermoviedown.pw | open nginx autoindex, `Movies/<year>/<Film>/` | 1,541 files / 2.04 TB indexed |

Not usable, with the reason: **m4ufree** (HLS-only, not a DDL site), **topmovies**
(NXDOMAIN at the `.club` registry), **nfmirror** (every id serves the same 10-minute
clip; audio/subs are real but video is a facade), **animedao** (522, domain monetised).

## Traps worth remembering

- **Decoy domains.** `1vegamovies.shop` is an 18 KB static page; the catalogue is behind
  its own redirect param. `movies4u`'s registry entry was a Google placeholder hiding a
  live site at `movies4u.one`. Probe before declaring anything dead.
- **Silent search failure.** On vegamoviez and rogmovies the REST `?search=` param is
  *ignored* - HTTP 200 with the latest posts, no error. A naive sweep looks successful
  and returns garbage. Always eyeball that returned titles match the query.
- **Sharded mirrors.** The six `dlN.sermoviedown.pw` hosts are NOT mirrors: dl11 and dl12
  share only 2 of 135 films. Crawl every live shard.
- **`pixeldrain.dev/u/<ref>` is an expiry signal, not a link.** HubCloud renders it
  *instead of* a signed URL when the token is dead. `hdhub4u_bypass.py` now excludes it
  at extraction and ranks it last, so an expiry reads as an expiry.
- **Fake ad gates.** ToonStream's "pick a shortener / 3-second dwell" is a client-side
  `setInterval`; `POST /api/access/ads/verify {"returnTo":...}` unlocks it outright. Worth
  probing `/api/access/*` on any site with an ad-lock.
- **One-shot `?sid=`.** UHDMovies-style gate links expire server-side after first use;
  always re-fetch the film page rather than replaying a captured sid.

## Coverage measurement

Running `scripts/multisource.py --plan --limit 30` over films that had no links gave
10 links for 8 films (27%), dominated by vegamovies. The weak point is not resolution
but **search**: several modules' search returns nothing for an arbitrary catalogue title,
so the next gain is per-site search, not more resolvers.

## Second pass additions (16 sources total)

| site | live domain | chain | verified |
|---|---|---|---|
| hindmoviez | v5.hindmovie.im | series: `mvlink.blog/web/<id>` -> `hshare.lol` -> `hcloud.ink` double-b64 -> workers.dev | 124 MB, `1a45dfa3`, **206** |
| rtally | rtally.site | Sanity `/post/<slug>` -> vcloud double-b64 -> `pixeldrain.dev/api/file/<id>` | 3.79 GB, **206** |

Dropped from the registry: **multimovies** (streaming embeds only - zero download links in
~40,000 sitemap URLs, so it never was a source), **animedao** (522, monetised).

### PixelDrain is a first-class source

`https://pixeldrain.dev/api/file/<id>?download` needs no auth, honours Range (206) and
resumes. vcloud pages advertise two ids per release and **the first in markup is a dead
decoy** - probe each with `Range: bytes=0-0` before trusting it.

### Matcher correctness

`multisource.good_match()` rejects an explicit wrong year outright, and when a candidate
title carries no year at all it now demands an exact name match. Without that rule
*Zodiac (2007)* matched *This Is the Zodiac Speaking (2024)* - a silent wrong-film, which
is worse than a miss.
