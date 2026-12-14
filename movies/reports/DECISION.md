# Where the bytes can come from — measured, not assumed

Everything below is from real runs: three probe sweeps over the FMHY download-site list
(from a GitHub runner), a BitTorrent reachability series, and the 111477 measurements
from earlier. Runner = `ubuntu-latest` on Azure, the IP the pipeline was meant to use.

## What a GitHub runner can and cannot do

| capability | result | evidence |
|---|---|---|
| Clear Cloudflare on a normal site | **yes** | FlareSolverr minted a cookie; `a.111477.xyz` listing answered `200`, 11 977 B |
| Download from `p.111477.xyz` (the actual films) | **no** | `429 Retry-After: 10` → `403` → `429` over 20 min, never served a byte |
| Reach UDP trackers / DHT | **yes** | 4 DHT nodes replied; `tracker.opentrackr.org` returned 2 peers |
| Reach HTTP trackers | **no** | announce request logged, never answered |
| Actually move torrent pieces | **no** | `CN:1`, 160 KiB/s decaying to 29 KiB/s → ~59 h ETA for a 6 GiB test file |
| Plain HTTPS download from an ordinary host | **yes** | (GitHub Actions, pip, etc. all normal) |

Conclusion: a runner is a fine *downloader* but it cannot obtain torrent peers, and the
111477 file host has permanently rate-limited Azure ranges.

## The FMHY download-site list, three passes

76 curated sites from `fmhy.net/video#download-sites`:

* **pass 1** (reachability + search surface): 17 searchable, 13 Cloudflare-challenged, 44 no
  detectable search form.
* **pass 2** (search paths `/search/<q>`, `?s=<q>`, …): 40 searchable.
* **pass 3** (a real browser, 120 s per site, clicking quality/download buttons and watching
  every request): **0 sites yielded a usable file URL**. Two apparent hits were false
  positives — a private signed GCS object (403) and a forum theme's `.mp4`.
  The right movie page was reached on 23 of 40 sites; the links behind it are either
  ad-interstitial chains or JS players.

**No DDL site in that list exposes an unauthenticated direct link.** Their real links are
RapidGator/Keep2Share (needs debrid), or behind a hub the JS never rendered for us.
They are excellent *metadata*, useless as *bytes*.

## What is genuinely programmable

| source | surface | note |
|---|---|---|
| YTS | `yts.lt/api/v2/list_movies.json?query_term=` | title, year, quality, size, seeders, IMDb id, `.torrent` + magnet |
| Knaben | `POST api.knaben.org/v1` | widest coverage, 88 hits for Thunderbolts, magnet per result |
| apibay (TPB) | `apibay.org/q.php?q=` | bare `info_hash` + size + seeders |
| BitSearch | `bitsearch.to/api/v1/search` | hash, size, seeders |
| anime trackers (nyaa, animetosho, nibl) | RSS/JSON | anime only; no live-action results |

Matching catalogue → these sources is solved: `scripts/match_probe.py` scored **8/8
confident** across diverse titles and rejected 7 adversarial candidates, including
`The Twisters` (2024) — The Asylum mockbuster, same year, same resolution, 100 seeders —
and `28 Years Later: The Bone Temple` (2026), a sequel one year off.

## So there are exactly three ways to finish

| plan | how | cost | status |
|---|---|---|---|
| **A. Debrid bridge** | catalogue → YTS/Knaben match → debrid resolves magnet/torrent to an HTTPS link on their CDN → runner downloads fast, verifies, deletes | ~€3/mo (Real-Debrid) or ~€2.5 (AllDebrid) | only missing piece: an API key |
| **B. Seedbox/VPS** | same match, torrent client on a $4/mo box, then HTTPS pull or direct storage | $4/mo | works, but you already pay for storage there |
| **C. Local only** | torrent client at home, catalogue as the wanted-list | free | limited by your line |

An API key for A/B is the single blocking dependency. Matching, verification
(`scripts/verify_movie.py`), queueing (`massdl.py`), deletion and the job summary are all
already built and tested.
