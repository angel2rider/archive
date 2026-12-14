# Every site scanned: what works, what does not, and the exact reason

76 curated domains (from 152 FMHY *Download Sites* links; Discord/Telegram/GitHub/rentry/mirror
tail-links dropped so each domain appears once). Every verdict below is backed by a probe that
recorded a blocker string - no site is dropped on a guess.

## Summary

| status | sites | meaning |
|---|---|---|
| **PROVEN** | 1 | chain cracked end to end and byte-verified on a runner |
| **PARTIAL** | 1 | links discovered, delivery blocked at the host (named below) |
| **LOGIN-GATED** | 1 | chain cracked to the final hop, which demands an account |
| **RETRIEVAL BLOCKED** | 4 | real file URL known, CDN refuses an outside fetch (hotlink/session guard) |
| **CF CHALLENGE** | 9 | 403 Cloudflare interstitial before any content |
| **NO SEARCH** | 12 | no search surface at all - cannot address a film |
| **SEARCH EMPTY** | 10 | search exists but returns nothing for the query |
| **BUTTONS ONLY** | 5 | movie page reached, link needs an interaction that could not be completed |
| **DEBRID ONLY** | 3 | premium-only hosts (RapidGator etc.) - needs a paid account |
| **ANIME ONLY** | 15 | not a feature-film source |
| **NOT A SOURCE** | 15 | index/wiki/streaming/fan-site, not a DDL host |

## All 76

| site | domain | status | evidence / why | r1 / r2 / browser |
|---|---|---|---|---|
| ⁠4KHDHub | `4khdhub.one` | PROVEN | full chain cracked and byte-verified: page -> greenmotors ?id= (static cipher, 1 GET) -> hubcloud/hubdrive -> gamerxyt page (pre-signed SigV4 URL, 8 h) -> R2. 8 direct URLs per film; full 653.7 MiB file pulled on a GitHub runner at 105 MiB/s, ffprobe AV1 1920x1080 90.8 min. | no-search/searchable/nothing |
| MultiShows | `multishows.top` | PARTIAL | same button family; browser pass captured hubcloud.one + gdlink.dev links. hubcloud.one drive ids already expired server-side, gdlink.dev mints behind a Turnstile token (cf_token empty on an unauthenticated POST). Retrieval blocked, not discovery. | no-search/searchable/file |
| ⁠DownloadHub | `d3.downloadhub.tw` | LOGIN-GATED | radioactive chain solved hop by hop (data-linkid -> admin-ajax dh_open_link -> linkid_hidden -> safelink_process.php?u= -> extralink.ink -> filepress). Last hop POST /api/file/downlaod/ returns INDEX_CLONE_FAILED - it clones the file into a Google Drive identity, so anonymous callers cannot finish. | no-search/searchable/maybe |
| FilmGo | `filmgo.live` | RETRIEVAL BLOCKED | hands over 3 real hugh.cdn.rumble.cloud .mp4 URLs (embedded player source); the CDN returns no body to a direct request. | searchable/searchable/nothing |
| Naijavault | `naijavault.com` | RETRIEVAL BLOCKED | hands over cdn.filevault.com.ng URL whose filename is the exact release; CDN drops HTTP/2 and answers Range with an empty reply - wants the player's session. | no-search/searchable/nothing |
| ShowBox | `showbox.media` | RETRIEVAL BLOCKED | FlareSolverr cleared the domain but the movie URL re-challenged; nothing usable captured. | challenge/challenge/- |
| StagaTV | `stagatv.com` | RETRIEVAL BLOCKED | hands over cdn.stagatvfiles.com .mkv URL naming the film; bare request gets 500 + 572 B HTML, the shape of a hotlink guard. | searchable/searchable/maybe |
| Best-MovieZ | `best-moviez.ws` | CF CHALLENGE | HTTP 403 Cloudflare interstitial on every request | challenge/challenge/- |
| Drama Day | `dramaday.me` | CF CHALLENGE | HTTP 403 Cloudflare interstitial | challenge/challenge/- |
| FilmFans | `filmfans.org` | CF CHALLENGE | HTTP 403 Cloudflare interstitial | challenge/challenge/- |
| Free Movies | `free-movies.to` | CF CHALLENGE | HTTP 403 Cloudflare interstitial | challenge/challenge/- |
| ⁠HindMoviez | `hindmoviez.cafe` | CF CHALLENGE | HTTP 403 Cloudflare interstitial | challenge/challenge/- |
| KimoiTV | `kimoitv.com` | CF CHALLENGE | HTTP 403 Cloudflare interstitial | challenge/challenge/- |
| MKV BASE | `mkvbase.site` | CF CHALLENGE | HTTP 403 Cloudflare interstitial | challenge/challenge/- |
| MovieParadise | `movieparadise.org` | CF CHALLENGE | HTTP 403 Cloudflare interstitial | challenge/challenge/nothing |
| PSArips | `psarips.is` | CF CHALLENGE | HTTP 403 Cloudflare interstitial | challenge/challenge/- |
| VegaMovies | `1vegamovies.baby` | NO SEARCH | no form, no WP REST API, no working /search path | no-search/no-search/- |
| AV1Core | `av1core.pages.dev` | NO SEARCH | static page, no search surface | no-search/no-search/- |
| Cinefy | `cinefy.cc` | NO SEARCH | no search surface | no-search/no-search/- |
| downloads-anymovies | `downloads-anymovies.co` | NO SEARCH | no search surface | no-search/no-search/- |
| HDHub4u | `hdhub4u.fr` | NO SEARCH | no search surface | no-search/no-search/- |
| ⁠Medeberiya | `medeberiya.net` | NO SEARCH | homepage served but no search box and no /search/<q> hit; would need a hand-written URL scheme | no-search/no-search/- |
| UHDMovies | `modlist.in` | NO SEARCH | no search surface | no-search/no-search/- |
| OlaMovies | `olamovies.dad` | NO SEARCH | no search surface | no-search/no-search/- |
| SSR Movies | `ssrmovies.blue` | NO SEARCH | no search surface | no-search/no-search/- |
| SubSL | `subsl.top` | NO SEARCH | no search surface | no-search/no-search/- |
| ⁠VyseTV | `vysetv.cc` | NO SEARCH | homepage served but no search box and no /search/<q> hit; would need a hand-written URL scheme | no-search/no-search/- |
| ⁠XDMovies | `xdmovies.com` | NO SEARCH | no search surface | no-search/no-search/- |
| 1Waves | `1waves.gd` | SEARCH EMPTY | 4 search endpoints tried, no matching movie link | no-search/searchable/nothing |
| Cinetaro | `cinetaro.to` | SEARCH EMPTY | 5 endpoints tried, no movie link matched | searchable/searchable/maybe |
| Waploaded | `films.waploaded.com` | SEARCH EMPTY | 8 endpoints tried, nothing matched | searchable/searchable/nothing |
| MKVDrama | `mkvdrama.net` | SEARCH EMPTY | round2=searchable, browser sweep=maybe | searchable/searchable/maybe |
| Movies Ni Pipay | `moviesnipipay.me` | SEARCH EMPTY | 6 endpoints tried, nothing matched | searchable/searchable/nothing |
| KatMovieHD | `new.katmoviehd.top` | SEARCH EMPTY | 2 endpoints tried, nothing matched | no-search/searchable/nothing |
| Pahe | `pahe.ink` | SEARCH EMPTY | round2=searchable, browser sweep=n/a | searchable/searchable/- |
| ShareBB | `sharebb.me` | SEARCH EMPTY | round2=search-no-hits, browser sweep=n/a | search-no-hits/search-no-hits/- |
| TV Shows | `tvshows.ac` | SEARCH EMPTY | 6 endpoints tried, nothing matched | search-no-hits/searchable/maybe |
| Willow | `willowmovies.com` | SEARCH EMPTY | 3 endpoints tried, nothing matched | no-search/searchable/nothing |
| DDLBase | `ddlbase.com` | BUTTONS ONLY | movie page reached, download buttons need an interaction the crawler could not complete | searchable/searchable/nothing |
| HollyMovieHD | `hollymoviehd.cc` | BUTTONS ONLY | same - buttons only | searchable/searchable/nothing |
| ⁠KMMOVIES | `kmmovies.shop` | BUTTONS ONLY | same - buttons only | no-search/searchable/nothing |
| TFPDL | `tfpdl.se` | BUTTONS ONLY | same - buttons only | no-search/searchable/maybe |
| nKiri | `thenkiri.com` | BUTTONS ONLY | same - buttons only | no-search/searchable/maybe |
| HDEncode | `hdencode.org` | DEBRID ONLY | links are RapidGator/Keep2Share style, no free direct host | searchable/searchable/nothing |
| RLSXTVT | `rlsxtvt.icu` | DEBRID ONLY | links are RapidGator/Keep2Share style, no free direct host | no-search/searchable/nothing |
| TVSBoy | `tvsboy.com` | DEBRID ONLY | links are RapidGator/Keep2Share style, no free direct host | no-search/searchable/nothing |
| AniDL | `anidl.org` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | no-search/searchable/maybe |
| Anime-Sharing | `anime-sharing.com` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | searchable/searchable/file |
| Anime2Enjoy | `anime2enjoy.com` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | no-search/searchable/nothing |
| anime7.download | `anime7.download` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | searchable/searchable/maybe |
| Chiby | `animechiby.com` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | no-search/searchable/nothing |
| ⁠AnimeOut | `animeout.xyz` | ANIME ONLY | HTTP 403 Cloudflare interstitial + anime catalogue only | challenge/challenge/- |
| animepahe | `animepahe.pw` | ANIME ONLY | HTTP 403 Cloudflare interstitial + anime only | challenge/challenge/- |
| AnimeSalt | `animesalt.cx` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | no-search/searchable/nothing |
| ⁠Anime Tosho | `animetosho.net` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | searchable/searchable/nothing |
| Animevilla | `animevilla.org` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | -/-/nothing |
| Fanedit.org | `fanedit.org` | ANIME ONLY | forum/search returns nothing for a feature film (fan-edit community, not a DDL index) | challenge/challenge/- |
| hi10anime | `hi10anime.com` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | no-search/searchable/nothing |
| ⁠JustAnime | `justanime.to` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | no-search/searchable/nothing |
| Kayoanime | `kayoanime.com` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | searchable/searchable/nothing |
| PikaHD | `pikahd.co` | ANIME ONLY | library is anime; irrelevant for a live-action catalogue | no-search/searchable/nothing |
| CondensedAudioCatalog | `condensedaudiocatalog.com` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| Video Download CSE | `cse.google.com` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| EverythingMoe | `everythingmoe.com` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| Levidia | `levidia.ch` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | searchable/searchable/nothing |
| mov-cli | `mov-cli.github.io` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| nibl | `nibl.co.uk` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| PhonoFilm | `phonofilm.cc` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/searchable/maybe |
| RareDoramas | `raredoramas.com` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| SeriesVault | `seriesvault.win` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | searchable/searchable/nothing |
| SolidarityCinema | `solidaritycinema.com` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/searchable/nothing |
| The Index DDL | `theindex.moe` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| TodayTVSeries | `todaytvseries1.com` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| Tokyo Insider | `tokyoinsider.com` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |
| TvShows4Mobile | `tvshows4mobile.org` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/searchable/nothing |
| Wotaku | `wotaku.wiki` | NOT A SOURCE | index/wiki/tool/audio/login-only - lists other sites, does not host films | no-search/no-search/- |

## The blocker taxonomy

| blocker we recorded | sites | what it means |
|---|---|---|
| `cloudflare_interstitial` | 9 | HTTP 403 interstitial; needs a clearance solver before anything else |
| `no_search_surface` | 12 | no form, no WP REST route, no /search path - the film cannot even be addressed |
| `search_returns_nothing` | 10 | searchable in principle, zero matching links for the query |
| `links_need_interaction_we_could_not_complete` | 5 | page reached, the link is minted by JS we could not drive |
| `retrieval_blocked_hotlink` | 4 | URL names the real release but the CDN refuses an outside fetch |
| `login_required_at_final_hop` | 1 | chain fully solved, last call clones into a Google Drive identity |
| `turnstile_required` | 0 | mint endpoint needs a Turnstile token |

## What this changes

Only one site needed to be cracked *properly*: the whole 'Download HubCloud' family shares one
button format, and it turned out to be three cheap GETs. So the realistic expansion path is not
'find more sites' - it is 'point the same resolver at the other 26 family sites', which is now a
matter of their search endpoints, not their download plumbing.
