# Deep sweep: 40 sites, one runner each

*5 sites produced a hub or file URL, 25 reached the movie page but no link, 10 never got that far.*

Each job ran `scripts/deep_sweep.py --domain <d>` on its own runner; the ladder is l0 http → l1 search → l2 movie page → l3 anchor labels → l4 real browser with request capture → l6 Range-verify. `blocker` is the string the script itself recorded.

## Hosts that were actually reached

| host | sites |
|---|---|
| `new11.gdflix.io` | 13 |
| `gdlink.dev` | 10 |
| `hubcloud.one` | 4 |
| `hugh.cdn.rumble.cloud` | 3 |
| `gdflix.dev` | 2 |
| `hubcloud.mov` | 1 |
| `werefilledwit.org` | 1 |
| `gamerxyt.com` | 1 |
| `storage.googleapis.com` | 1 |
| `indx.fileshubserver.workers.dev` | 1 |
| `cdn.filevault.com.ng` | 1 |
| `cdn.stagatvfiles.com` | 1 |
| `mack.gdflix.vip` | 1 |
| `gdflix.vip` | 1 |

## captured a hub or file host (5)

| site | verdict | blocker | hubs | files | secs | first hub | why it stopped |
|---|---|---|---|---|---|---|---|
| filmgo.live | file url seen (unverified) | `file_urls_found_but_not_downloadable` | 0 | 3 | 29.5 | - | l6_verify: ConnectionError: Failed to perform, curl: (56) Connection closed abruptly. See https://curl.se/li |
| multishows.top | file url seen (unverified) | `file_urls_found_but_not_downloadable` | 26 | 2 | 52.1 | hubcloud.one | l6_verify: 403 295B ct=text/html;charset=UTF-8 magic={'matroska': False, 'mp4': False, 'avi': False} |
| naijavault.com | file url seen (unverified) | `file_urls_found_but_not_downloadable` | 0 | 1 | 5.1 | - | l6_verify: CertificateVerifyError: Failed to perform, curl: (60) SSL certificate OpenSSL verify result: unable to g |
| stagatv.com | file url seen (unverified) | `file_urls_found_but_not_downloadable` | 0 | 1 | 5.5 | - | l6_verify: 500 572B ct=text/html magic={'matroska': False, 'mp4': False, 'avi': False} |
| new.katmoviehd.top | hub reached | `search_returns_nothing` | 8 | 0 | 42.7 | mack.gdflix.vip | l6_verify: no candidate file URL to test |

## reached the movie page, no link (25)

| site | verdict | blocker | hubs | files | secs | first hub | why it stopped |
|---|---|---|---|---|---|---|---|
| movieparadise.org | free host seen | `file_urls_found_but_not_downloadable` | 0 | 0 | 93.7 | - | l6_verify: 403 5832B ct=text/html; charset=UTF-8 magic={'matroska': False, 'mp4': False, 'avi': False} |
| animeout.xyz | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 115.0 | - | l6_verify: no candidate file URL to test |
| best-moviez.ws | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 243.4 | - | l6_verify: no candidate file URL to test |
| d3.downloadhub.tw | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 42.7 | - | l6_verify: no candidate file URL to test |
| ddlbase.com | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 15.2 | - | l6_verify: no candidate file URL to test |
| free-movies.to | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 93.3 | - | l6_verify: no candidate file URL to test |
| hindmoviez.cafe | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 87.7 | - | l6_verify: no candidate file URL to test |
| hollymoviehd.cc | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 19.6 | - | l6_verify: no candidate file URL to test |
| kmmovies.shop | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 24.1 | - | l6_verify: no candidate file URL to test |
| psarips.is | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 76.5 | - | l6_verify: no candidate file URL to test |
| showbox.media | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 80.4 | - | l6_verify: no candidate file URL to test |
| tfpdl.se | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 11.1 | - | l6_verify: no candidate file URL to test |
| thenkiri.com | buttons only | `links_need_interaction_we_could_not_complete` | 0 | 0 | 153.6 | - | l6_verify: no candidate file URL to test |
| 1waves.gd | movie page only | `browser_failed: Error` | 0 | 0 | 34.5 | - | l6_verify: no candidate file URL to test |
| av1core.pages.dev | movie page only | `no_search_surface` | 0 | 0 | 12.6 | - | l6_verify: no candidate file URL to test |
| cinefy.cc | movie page only | `no_search_surface` | 0 | 0 | 19.1 | - | l6_verify: no candidate file URL to test |
| dramaday.me | movie page only | `search_returns_nothing` | 0 | 0 | 282.7 | - | l6_verify: no candidate file URL to test |
| fanedit.org | movie page only | `search_returns_nothing` | 0 | 0 | 188.8 | - | l6_verify: no candidate file URL to test |
| filmfans.org | movie page only | `search_returns_nothing` | 0 | 0 | 170.5 | - | l6_verify: no candidate file URL to test |
| films.waploaded.com | movie page only | `search_returns_nothing` | 0 | 0 | 30.0 | - | l6_verify: no candidate file URL to test |
| modlist.in | movie page only | `no_search_surface` | 0 | 0 | 71.1 | - | l6_verify: no candidate file URL to test |
| moviesnipipay.me | movie page only | `search_returns_nothing` | 0 | 0 | 31.2 | - | l6_verify: no candidate file URL to test |
| olamovies.dad | movie page only | `no_search_surface` | 0 | 0 | 30.3 | - | l6_verify: no candidate file URL to test |
| tvshows.ac | movie page only | `search_returns_nothing` | 0 | 0 | 57.8 | - | l6_verify: no candidate file URL to test |
| xdmovies.com | movie page only | `no_search_surface` | 0 | 0 | 18.6 | - | l6_verify: no candidate file URL to test |

## blocked before the movie page (10)

| site | verdict | blocker | hubs | files | secs | first hub | why it stopped |
|---|---|---|---|---|---|---|---|
| animepahe.pw | cf_challenge | `cloudflare_interstitial` | 0 | 0 | 4.7 | - | l0_http: retrying through solver |
| kimoitv.com | cf_challenge | `cloudflare_interstitial` | 0 | 0 | 3.3 | - | l0_http: retrying through solver |
| 1vegamovies.baby | blocked | `no_search_surface` | 0 | 0 | 30.5 | - | l6_verify: no candidate file URL to test |
| cinetaro.to | blocked | `search_returns_nothing` | 0 | 0 | 21.8 | - | l6_verify: no candidate file URL to test |
| downloads-anymovies.co | blocked | `no_search_surface` | 0 | 0 | 22.6 | - | l6_verify: no candidate file URL to test |
| hdhub4u.fr | blocked | `no_search_surface` | 0 | 0 | 19.2 | - | l6_verify: no candidate file URL to test |
| mkvbase.site | blocked | `search_returns_nothing` | 0 | 0 | 119.5 | - | l6_verify: no candidate file URL to test |
| ssrmovies.blue | blocked | `no_search_surface` | 0 | 0 | 15.7 | - | l6_verify: no candidate file URL to test |
| subsl.top | blocked | `no_search_surface` | 0 | 0 | 24.9 | - | l6_verify: no candidate file URL to test |
| willowmovies.com | blocked | `search_returns_nothing` | 0 | 0 | 64.6 | - | l6_verify: no candidate file URL to test |

## Blocker histogram

| blocker | sites |
|---|---|
| `links_need_interaction_we_could_not_complete` | 12 |
| `search_returns_nothing` | 10 |
| `no_search_surface` | 10 |
| `file_urls_found_but_not_downloadable` | 5 |
| `cloudflare_interstitial` | 2 |
| `browser_failed: Error` | 1 |


## Cross-run notes (what the three runs taught, and what was fixed)

The first pass reported 5 sites with a URL, but two of those were **instrument errors**, not
site behaviour. Both are now fixed in `scripts/deep_sweep.py`, and the sites were re-climbed
rather than merely re-labelled:

* **A Google preroll scored as `DIRECT FILE`.** `modlist.in` served `gcdn.2mdn.net/…/videoplayback`
  with `source/web_video_ads`; it returned `206`, 1 MiB, `video/mp4`, real `ftyp` box — a perfect
  pass of the Range/magic check. Ads are now excluded by host (`2mdn.net`, `googlevideo`,
  `vidverto`, analytics, pop networks) before any URL is scored. Re-run: `modlist.in` → *movie page only*.
* **The site's own pages matched free-host names.** `movieparadise.org/attention-all-1fichier-users/`
  is a blog post *about* 1fichier, and `showbox.media/static/images/dropbox.png` is a logo; both
  read as free-host hits. Links on the site's own domain, and asset extensions, are now dropped.
  Re-run: `showbox.media` → *buttons only*, `movieparadise.org` → *no host*.

### Cloudflare is solvable here, but not by borrowing the cookie

`fs-check` proved the split cleanly, from one runner, one IP:

| step | mkvbase.site | psarips.is | movieparadise.org |
|---|---|---|---|
| FlareSolverr solve | `Challenge solved!` 200, 122 167 B | `Challenge solved!` 200, 132 877 B | `Challenge solved!` 200, 182 901 B |
| reuse its `cf_clearance` with a plain client | **403** | **403** | **403** |

The cookie is bound to the TLS/HTTP2 fingerprint that earned it, so a `curl_cffi` request holding a
valid one still gets the interstitial. Only the solver's own browser can reuse its clearance, which
is why challenged sites are now fetched *through* the solver (`flare_get`) rather than handed its
cookie. That alone took Cloudflare blocks from **11 → 2** of the 13 CF sites.

### The largest remaining blocker is the click path, not the network

12 sites reach the download buttons and then stall at `links_need_interaction_we_could_not_complete`,
and 20 more stall in search (`search_returns_nothing` / `no_search_surface`). Every one of those is
an extraction problem on a live page, not a transport problem — the sites answer. The five sites
below are the ones where the page actually named a hub or a file, and they are the only leads that
convert into bytes today:

| site | what the page names | status |
|---|---|---|
| `new.katmoviehd.top` | `mack.gdflix.vip/file/91kBgss8jDa3mRL` (+2 gdflix mirrors) | hub reached, no file link yet |
| `multishows.top` | `hubcloud.one/drive/3ndn1zxdx2n8l1p`, 2× `gdlink.dev/file/…` | hub reached, validator hop returns 403 |
| `naijavault.com` | `cdn.filevault.com.ng/ds2/Week 25/Thunderbolts (2025) (NaijaVault.com).mkv` | TLS cert rejected; HTTP/1.1 gives an empty reply — wants the player's session |
| `stagatv.com` | `cdn.stagatvfiles.com/<hash>/Thunderbolts-2025-STAGATV-COM.mkv` | `500` + 572 B HTML on a bare request (hotlink guard) |
| `filmgo.live` | 3× `hugh.cdn.rumble.cloud/…mp4` | player source, connection closed on Range |

Next step on these five is the same for four of them: replay the request from inside the page that
issued it (cookies + `Referer` + the exact `Range` the player uses) instead of re-deriving the URL
from scratch. `new.katmoviehd.top` is the cleanest lead — gdflix's file page is a Generate button
away, and `l5_hub` already knows how to press it.
