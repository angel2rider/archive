# Every site scanned, and why it stayed or went

76 curated sites (from 152 links in FMHY's *Download Sites* section: Discord/Telegram/
GitHub/rentry/mirror tail-links were dropped, leaving one primary URL per domain).

Column `r1` = plain-HTTP probe from a runner, `r2` = same site after trying `/search/<q>`, `?s=`, …,
`sweep` = real browser, 120 s, clicking download/quality buttons and watching every request.

| site | domain | r1 | r2 | browser | verdict | why |
|---|---|---|---|---|---|---|
| ⁠4KHDHub | 4khdhub.one | no-search | searchable | nothing | **BUILD NOW** | movie page carries 16 'Download HubCloud/HubDrive' buttons; href is an encrypted redirect (greenmotors ?id=), so only a decryptor  |
| VegaMovies | 1vegamovies.baby | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| 1Waves | 1waves.gd | no-search | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| AV1Core | av1core.pages.dev | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| Cinefy | cinefy.cc | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| Cinetaro | cinetaro.to | searchable | searchable | maybe | **likely same family** | DDL movie page reached (maybe); same 'Download <hub>' pattern as 4khdhub, unverified |
| ⁠DownloadHub | d3.downloadhub.tw | no-search | searchable | maybe | **likely same family** | DDL movie page reached (maybe); same 'Download <hub>' pattern as 4khdhub, unverified |
| DDLBase | ddlbase.com | searchable | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| downloads-anymovies | downloads-anymovies.co | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| FilmGo | filmgo.live | searchable | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| Waploaded | films.waploaded.com | searchable | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| HDHub4u | hdhub4u.fr | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| HollyMovieHD | hollymoviehd.cc | searchable | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| ⁠KMMOVIES | kmmovies.shop | no-search | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| UHDMovies | modlist.in | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| Movies Ni Pipay | moviesnipipay.me | searchable | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| MultiShows | multishows.top | no-search | searchable | file | **likely same family** | DDL movie page reached (file); same 'Download <hub>' pattern as 4khdhub, unverified |
| Naijavault | naijavault.com | no-search | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| KatMovieHD | new.katmoviehd.top | no-search | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| OlaMovies | olamovies.dad | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| SSR Movies | ssrmovies.blue | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| StagaTV | stagatv.com | searchable | searchable | maybe | **likely same family** | DDL movie page reached (maybe); same 'Download <hub>' pattern as 4khdhub, unverified |
| SubSL | subsl.top | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| TFPDL | tfpdl.se | no-search | searchable | maybe | **likely same family** | DDL movie page reached (maybe); same 'Download <hub>' pattern as 4khdhub, unverified |
| nKiri | thenkiri.com | no-search | searchable | maybe | **likely same family** | DDL movie page reached (maybe); same 'Download <hub>' pattern as 4khdhub, unverified |
| TV Shows | tvshows.ac | search-no-hits | searchable | maybe | **likely same family** | DDL movie page reached (maybe); same 'Download <hub>' pattern as 4khdhub, unverified |
| Willow | willowmovies.com | no-search | searchable | nothing | **likely same family** | DDL movie page reached (nothing); same 'Download <hub>' pattern as 4khdhub, unverified |
| ⁠XDMovies | xdmovies.com | no-search | no-search | - | **likely same family** | DDL movie page reached (no-search); same 'Download <hub>' pattern as 4khdhub, unverified |
| ⁠AnimeOut | animeout.xyz | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| animepahe | animepahe.pw | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| Best-MovieZ | best-moviez.ws | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| Drama Day | dramaday.me | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| Fanedit.org | fanedit.org | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| FilmFans | filmfans.org | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| Free Movies | free-movies.to | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| ⁠HindMoviez | hindmoviez.cafe | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| KimoiTV | kimoitv.com | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| MKV BASE | mkvbase.site | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| MovieParadise | movieparadise.org | challenge | challenge | nothing | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| PSArips | psarips.is | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| ShowBox | showbox.media | challenge | challenge | - | **CF challenge** | plain runner request got 'Just a moment' (status 403); solvable with FlareSolverr, then same extraction work as anyone else |
| HDEncode | hdencode.org | searchable | searchable | nothing | **debrid only** | links are RapidGator/Keep2Share style, no free direct host |
| RLSXTVT | rlsxtvt.icu | no-search | searchable | nothing | **debrid only** | links are RapidGator/Keep2Share style, no free direct host |
| TVSBoy | tvsboy.com | no-search | searchable | nothing | **debrid only** | links are RapidGator/Keep2Share style, no free direct host |
| ⁠Medeberiya | medeberiya.net | no-search | no-search | - | **no search surface** | homepage served but no search box and no /search/<q> hit; would need a hand-written URL scheme |
| ⁠VyseTV | vysetv.cc | no-search | no-search | - | **no search surface** | homepage served but no search box and no /search/<q> hit; would need a hand-written URL scheme |
| AniDL | anidl.org | no-search | searchable | maybe | **anime only** | library is anime; irrelevant for a live-action catalogue |
| Anime-Sharing | anime-sharing.com | searchable | searchable | file | **anime only** | library is anime; irrelevant for a live-action catalogue |
| Anime2Enjoy | anime2enjoy.com | no-search | searchable | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| anime7.download | anime7.download | searchable | searchable | maybe | **anime only** | library is anime; irrelevant for a live-action catalogue |
| Chiby | animechiby.com | no-search | searchable | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| AnimeSalt | animesalt.cx | no-search | searchable | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| ⁠Anime Tosho | animetosho.net | searchable | searchable | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| Animevilla | animevilla.org | - | - | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| hi10anime | hi10anime.com | no-search | searchable | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| ⁠JustAnime | justanime.to | no-search | searchable | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| Kayoanime | kayoanime.com | searchable | searchable | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| PikaHD | pikahd.co | no-search | searchable | nothing | **anime only** | library is anime; irrelevant for a live-action catalogue |
| CondensedAudioCatalog | condensedaudiocatalog.com | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| Video Download CSE | cse.google.com | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| EverythingMoe | everythingmoe.com | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| Levidia | levidia.ch | searchable | searchable | nothing | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| mov-cli | mov-cli.github.io | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| nibl | nibl.co.uk | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| PhonoFilm | phonofilm.cc | no-search | searchable | maybe | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| RareDoramas | raredoramas.com | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| SeriesVault | seriesvault.win | searchable | searchable | nothing | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| SolidarityCinema | solidaritycinema.com | no-search | searchable | nothing | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| The Index DDL | theindex.moe | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| TodayTVSeries | todaytvseries1.com | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| Tokyo Insider | tokyoinsider.com | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| TvShows4Mobile | tvshows4mobile.org | no-search | searchable | nothing | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| Wotaku | wotaku.wiki | no-search | no-search | - | **not a source** | index/wiki/tool/audio/login-only - lists other sites, does not host films |
| MKVDrama | mkvdrama.net | searchable | searchable | maybe | **weak (searchable)** | round2=searchable, browser sweep=maybe |
| Pahe | pahe.ink | searchable | searchable | - | **weak (searchable)** | round2=searchable, browser sweep=n/a |
| ShareBB | sharebb.me | search-no-hits | search-no-hits | - | **weak (search-no-hits)** | round2=search-no-hits, browser sweep=n/a |
