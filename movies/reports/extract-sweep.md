# Download-site sweep — generic browser extractor, query "Thunderbolts 2025"

40 sites that round-1 probing called `searchable` were each driven for up to 120 s in a real
Chrome (system Chrome via Playwright, `scripts/extract.py`), 3 browsers at a time. Script: the
site's own search → first matching result → click quality/download buttons → watch every request
for `.mkv/.mp4` and for hub hosts (hubcloud, gdflix, filepress...).

**Result: no site produced a usable file URL for the movie.** Two sites reported one "file" URL;
both were verified and rejected (an ad/asset and a 403-protected storage object). No site reached
a hub page. Everything below is the evidence.

| domain | verdict | files | hubs | notes |
|---|---|---|---|---|
| anime-sharing.com | file | 1 | 0 | false positive: the 'file' is `styles/default/xenforo/add_to_home.mp4`, a forum UI asset |
| multishows.top | file | 1 | 0 | right movie page; mp4 is a Google Storage object that answers **403** (signed/private) — not usable |
| anidl.org | maybe | 0 | 0 | no movie page reached |
| anime7.download | maybe | 0 | 0 | no movie page reached |
| cinetaro.to | maybe | 0 | 0 | right movie page; anime site; the 'weak match' walked off to a google.com search result |
| d3.downloadhub.tw | maybe | 0 | 0 | right movie page; 204 anchors on the title page, quality tags present, 0 hub links in HTML, no download buttons |
| mkvdrama.net | maybe | 0 | 0 | right movie page; search results page only, never reached a title page |
| phonofilm.cc | maybe | 0 | 0 | no movie page reached |
| stagatv.com | maybe | 0 | 0 | right movie page; download page `pages.stagatv.com/download/thunderbolts-2025/` is a **404** |
| tfpdl.se | maybe | 0 | 0 | no movie page reached |
| thenkiri.com | maybe | 0 | 0 | no movie page reached |
| tvshows.ac | maybe | 0 | 0 | right movie page; search page only (redirects to tvshows.im), no result link |
| 1waves.gd | nothing | 0 | 0 | no movie page reached |
| 4khdhub.one | nothing | 0 | 0 | no movie page reached |
| anime2enjoy.com | nothing | 0 | 0 | right movie page |
| animechiby.com | nothing | 0 | 0 | right movie page |
| animesalt.cx | nothing | 0 | 0 | no movie page reached |
| animetosho.net | nothing | 0 | 0 | right movie page |
| animevilla.org | nothing | 0 | 0 | right movie page |
| ddlbase.com | nothing | 0 | 0 | right movie page |
| filmgo.live | nothing | 0 | 0 | right movie page |
| films.waploaded.com | nothing | 0 | 0 | right movie page |
| hdencode.org | nothing | 0 | 0 | right movie page |
| hi10anime.com | nothing | 0 | 0 | no movie page reached |
| hollymoviehd.cc | nothing | 0 | 0 | right movie page |
| justanime.to | nothing | 0 | 0 | right movie page |
| kayoanime.com | nothing | 0 | 0 | right movie page |
| kmmovies.shop | nothing | 0 | 0 | no movie page reached |
| levidia.ch | nothing | 0 | 0 | right movie page |
| movieparadise.org | nothing | 0 | 0 | right movie page |
| moviesnipipay.me | nothing | 0 | 0 | right movie page |
| naijavault.com | nothing | 0 | 0 | right movie page |
| new.katmoviehd.top | nothing | 0 | 0 | no movie page reached |
| pikahd.co | nothing | 0 | 0 | no movie page reached |
| rlsxtvt.icu | nothing | 0 | 0 | no movie page reached |
| seriesvault.win | nothing | 0 | 0 | right movie page |
| solidaritycinema.com | nothing | 0 | 0 | no movie page reached |
| tvsboy.com | nothing | 0 | 0 | no movie page reached |
| tvshows4mobile.org | nothing | 0 | 0 | no movie page reached |
| willowmovies.com | nothing | 0 | 0 | no movie page reached |

## Best concrete URL per site (160 chars)

| domain | URL |
|---|---|
| anime-sharing.com | `https://www.anime-sharing.com/styles/default/xenforo/add_to_home.mp4` |
| multishows.top | `https://storage.googleapis.com/mediastorage/1797093163669/pquvnqmlvcc/1956236069.mp4` |

## What the two "file" verdicts actually were

- `multishows.top` → https://multishows.top/movie/thunderbolts (reached without a search box) emitted `https://storage.googleapis.com/mediastorage/.../1956236069.mp4`. A `HEAD` on it returns **HTTP 403** with `application/xml` — a private/signed object, not a movie.
- `anime-sharing.com` → the regex matched `https://www.anime-sharing.com/styles/default/xenforo/add_to_home.mp4`, a XenForo theme asset. The site never found a Thunderbolts thread.

## Detail per site (first steps, truncated)

### anime-sharing.com — file (files 1, hubs 0, candidates 3)
- opened https://www.anime-sharing.com/ -> https://www.anime-sharing.com/ (Anime-Sharing Community)
- no search box found
- no matching result link
- clicked 2 candidate button(s)

### multishows.top — file (files 1, hubs 0, candidates 0)
- opened https://multishows.top/ -> https://multishows.top/ (Watch the Best Movies & TV Shows & Anime — MultiShows)
- no search box found
- result page -> https://multishows.top/movie/thunderbolts
- clicked 0 candidate button(s)

### anidl.org — maybe (files 0, hubs 0, candidates 12)
- opened https://anidl.org/ -> https://anidl.org/ (AniDL)
- no search box found
- no matching result link
- clicked 2 candidate button(s)

### anime7.download — maybe (files 0, hubs 0, candidates 12)
- opened https://anime7.download/ -> https://anime7.download/ (Download and Watch Anime Free | anime7.download)
- searched in-site -> https://anime7.download/
- no matching result link
- clicked 0 candidate button(s)

### cinetaro.to — maybe (files 0, hubs 0, candidates 1)
- opened https://cinetaro.to/ -> https://cinetaro.to/ (Cinetaro - Watch High Quality Movies & Webseries Online Free)
- searched in-site -> https://cinetaro.to/search?keyword=Thunderbolts+2025
- weak result match (score 1): https://www.google.com/search?q=anime+Thunderbolts+2025
- result page -> https://www.google.com/search?q=anime+Thunderbolts+2025&sei=ZHcda_mFOuSqhvcP28nu0Qg
- clicked 0 candidate button(s)

### d3.downloadhub.tw — maybe (files 0, hubs 0, candidates 12)
- opened https://d3.downloadhub.tw/ -> https://d6.downloadhub.tw/ (Downloadhub - Official Bollywood Hollywood & South Movies)
- searched in-site -> https://d6.downloadhub.tw/search.html?q=Thunderbolts+2025
- result page -> https://d6.downloadhub.tw/thunderbolts-2025-hindi-dubbed-dual-audio-bluray-full-movie/
- clicked 4 candidate button(s)

### mkvdrama.net — maybe (files 0, hubs 0, candidates 1)
- opened https://mkvdrama.net/ -> https://mkvdrama.net/ (Download Asian Dramas, Movies & Shows in HD | MkvDrama.net)
- searched in-site -> https://mkvdrama.net/search?q=Thunderbolts+2025
- weak result match (score 1): https://mkvdrama.net/search?q=Thunderbolts+2025#main-content
- result page -> https://mkvdrama.net/search?q=Thunderbolts+2025#main-content
- clicked 2 candidate button(s)

### phonofilm.cc — maybe (files 0, hubs 0, candidates 3)
- opened https://phonofilm.cc/ -> https://phonofilm.cc/ (PhonoFilm - Discover Movies, Series & More)
- no search box found
- no matching result link
- clicked 1 candidate button(s)

### stagatv.com — maybe (files 0, hubs 0, candidates 12)
- opened https://www.stagatv.com/ -> https://www9.stagatv.com/ (StagaTV - Best Movies and Series Site)
- searched in-site -> https://www9.stagatv.com/?s=Thunderbolts+2025
- result page -> https://www9.stagatv.com/thunderbolts-2025/
- clicked 3 candidate button(s)

### tfpdl.se — maybe (files 0, hubs 0, candidates 12)
- opened https://tfpdl.se/category/movies/ -> https://tfpdl.se/category/movies/ (Movies Archives - TFPDL)
- no search box found
- no matching result link
- clicked 0 candidate button(s)

### thenkiri.com — maybe (files 0, hubs 0, candidates 2)
- opened https://thenkiri.com/ -> https://thenkiri.com/ (Welcome To Nkiri | Download Hollywood Movies, Series & Drama)
- no search box found
- no matching result link
- clicked 2 candidate button(s)

### tvshows.ac — maybe (files 0, hubs 0, candidates 1)
- opened https://tvshows.ac/ -> https://tvshows.im/ (DOWNLOAD Tv Shows to watch offline on pc, Android. Free Tv S)
- searched in-site -> https://tvshows.im/search/Thunderbolts+2025
- weak result match (score 1): https://tvshows.im/search/Thunderbolts+2025#
- result page -> https://tvshows.im/search/Thunderbolts+2025#
- clicked 1 candidate button(s)

### 1waves.gd — nothing (files 0, hubs 0, candidates 0)
- opened http://1waves.gd/ -> https://www.1waves.gd/ (1Waves — Watch Movies, TV Shows & Anime Free in HD)
- searched in-site -> https://www.youtube.com/watch?v=jy4qYmf3TxA
- no matching result link
- clicked 0 candidate button(s)

### 4khdhub.one — nothing (files 0, hubs 0, candidates 0)
- opened https://4khdhub.one/ -> https://4khdhub.one/ (4KHDHub - High Quality Movies and TV Shows)
- no search box found
- no matching result link
- clicked 4 candidate button(s)

### anime2enjoy.com — nothing (files 0, hubs 0, candidates 0)
- opened https://www.anime2enjoy.com/ -> https://www.anime2enjoy.com/ (aNiMe2eNjoy – Your Small Sized Daily Anime Dose!)
- searched in-site -> https://www.anime2enjoy.com/?s=Thunderbolts+2025
- no matching result link
- clicked 0 candidate button(s)

### animechiby.com — nothing (files 0, hubs 0, candidates 0)
- opened https://www.animechiby.com/ -> https://www.animechiby.com/ (Anime ChibyAnime Chiby - Small Encoded Anime)
- searched in-site -> https://www.animechiby.com/?s=Thunderbolts+2025
- weak result match (score 1): https://www.animechiby.com/?s=Thunderbolts+2025#
- result page -> https://www.animechiby.com/?s=Thunderbolts+2025#
- clicked 0 candidate button(s)

### animesalt.cx — nothing (files 0, hubs 0, candidates 0)
- opened https://animesalt.cx/ -> https://animesalt.cx/ (Anime Salt - Watch Anime Cartoons in Your Language – Hindi, )
- no search box found
- no matching result link
- clicked 0 candidate button(s)

### animetosho.net — nothing (files 0, hubs 0, candidates 0)
- opened https://animetosho.net/ -> https://animetosho.net/ (Anime Tosho)
- searched in-site -> https://animetosho.net/search?q=Thunderbolts+2025
- weak result match (score 1): https://feed.animetosho.net/atom?q=Thunderbolts+2025
- result page -> https://feed.animetosho.net/atom?q=Thunderbolts+2025
- clicked 0 candidate button(s)

### animevilla.org — nothing (files 0, hubs 0, candidates 0)
- opened https://animevilla.org/az-list/ -> https://animevilla.org/az-list/ (A-Z Hindi Dubbed Anime List - AnimeVilla - Watch & Download )
- searched in-site -> https://animevilla.org/search/?s_keyword=Thunderbolts+2025
- no matching result link
- clicked 0 candidate button(s)

### ddlbase.com — nothing (files 0, hubs 0, candidates 0)
- opened https://ddlbase.com/ -> https://ddlbase.com/ (DDLBase.com - Your best source for HQ content)
- searched in-site -> https://ddlbase.com/search/Thunderbolts%202025/movie-tv-1080p-2160p-bdrip-remux-webdl-webrip
- no matching result link
- clicked 0 candidate button(s)

### filmgo.live — nothing (files 0, hubs 0, candidates 0)
- opened https://www.filmgo.live/ -> https://www.filmgo.live/ (FilmGo)
- searched in-site -> https://www.filmgo.live/search/?q=Thunderbolts+2025
- result page -> https://www.filmgo.live/film/thunderbolts-2025-dual-1080p-bluray-ddp5.1-x265/
- clicked 4 candidate button(s)

### films.waploaded.com — nothing (files 0, hubs 0, candidates 0)
- opened https://films.waploaded.com/movie -> https://films.waploaded.com/movie (Latest Movies in December 2026 ▷ Waploaded)
- searched in-site -> https://waploaded.com/search/Thunderbolts%202025/page/1
- result page -> https://waploaded.com/search/Thunderbolts%202025/page/1#
- clicked 0 candidate button(s)

### hdencode.org — nothing (files 0, hubs 0, candidates 0)
- opened https://hdencode.org/ -> https://hdencode.org/ (HDEncode.com – Download Movies and TV Shows)
- searched in-site -> https://hdencode.org/
- result page -> https://hdencode.org/thunderbolts-2025-3d-2160p-dsnp-web-dl-ddp5-1-atmos-dv-h-265-13-2-gb/
- clicked 1 candidate button(s)

### hi10anime.com — nothing (files 0, hubs 0, candidates 0)
- opened https://hi10anime.com/ -> https://hi10anime.com/ (Checking your browser before accessing. Just a moment...)
- no search box found
- no matching result link
- clicked 0 candidate button(s)

### hollymoviehd.cc — nothing (files 0, hubs 0, candidates 0)
- opened https://hollymoviehd.cc/ -> https://hollymoviehd.cc/ (HollyMovieHD - Free HD Movies and TV Shows)
- searched in-site -> https://hollymoviehd.cc/?s=Thunderbolts+2025
- no matching result link
- clicked 0 candidate button(s)

### justanime.to — nothing (files 0, hubs 0, candidates 0)
- opened https://justanime.to/ -> https://justanime.to/ (Watch Anime Online for Free with English Sub/Dub in HD · Jus)
- searched in-site -> https://justanime.to/search?query=Thunderbolts%202025
- weak result match (score 1): https://justanime.to/search?query=Thunderbolts%202025#main-content
- result page -> https://justanime.to/search?query=Thunderbolts%202025#main-content
- clicked 1 candidate button(s)

### kayoanime.com — nothing (files 0, hubs 0, candidates 0)
- opened https://kayoanime.com/ -> https://kayoanime.com/ (Kayoanime » News, Reviews & Updates of Anime)
- searched in-site -> https://kayoanime.com/?s=Thunderbolts+2025
- weak result match (score 1): https://kayoanime.com/?s=Thunderbolts+2025#
- result page -> https://kayoanime.com/?s=Thunderbolts+2025#
- clicked 0 candidate button(s)

### kmmovies.shop — nothing (files 0, hubs 0, candidates 0)
- opened https://kmmovies.shop/category/english/ -> https://kmmovies.boats/category/english/ (Download English Movies & TV Series 2026 | KMMovies)
- no search box found
- no matching result link
- clicked 0 candidate button(s)

### levidia.ch — nothing (files 0, hubs 0, candidates 0)
- opened https://www.levidia.ch/ -> https://www.levidia.ch/ (Levidia - Levidia.ch)
- search failed: Error
- result page -> https://www.levidia.ch/movie.php?watch=thunderbolts
- clicked 0 candidate button(s)

### movieparadise.org — nothing (files 0, hubs 0, candidates 0)
- opened https://movieparadise.org/ -> https://movieparadise.org/ (Movieparadise.org – Download from Rapidgator.net – New block)
- searched in-site -> https://movieparadise.org/?s=Thunderbolts+2025
- result page -> https://movieparadise.org/movies/thunderbolts/
- clicked 0 candidate button(s)

### moviesnipipay.me — nothing (files 0, hubs 0, candidates 0)
- opened https://moviesnipipay.me/ -> https://moviesnipipay.me/ (Movies Ni Pipay – Full Movies and TV Series Online)
- searched in-site -> https://moviesnipipay.me/?s=Thunderbolts+2025
- weak result match (score 1): https://moviesnipipay.me/?s=Thunderbolts+2025#
- result page -> https://moviesnipipay.me/?s=Thunderbolts+2025#
- clicked 0 candidate button(s)

### naijavault.com — nothing (files 0, hubs 0, candidates 0)
- opened https://www.naijavault.com/ -> https://www.naijavault.com/ (Naijavault | Top All Time Best Online Entertainment Storage)
- searched in-site -> https://www.naijavault.com/?s=Thunderbolts+2025
- no matching result link
- clicked 0 candidate button(s)

### new.katmoviehd.top — nothing (files 0, hubs 0, candidates 0)
- opened https://new.katmoviehd.top/ -> https://new.katmoviehd.top/ (Home)
- searched in-site -> https://new.katmoviehd.top/
- no matching result link
- clicked 0 candidate button(s)

### pikahd.co — nothing (files 0, hubs 0, candidates 0)
- opened https://pikahd.co/ -> https://new.pikahd.co/ (Home)
- searched in-site -> https://new.pikahd.co/
- no matching result link
- clicked 0 candidate button(s)

### rlsxtvt.icu — nothing (files 0, hubs 0, candidates 0)
- opened https://rlsxtvt.icu/ -> https://rlsxtvt.icu/ (RLS on DDL)
- no search box found
- no matching result link
- clicked 4 candidate button(s)

### seriesvault.win — nothing (files 0, hubs 0, candidates 0)
- opened https://seriesvault.win/ -> https://seriesvault.win/ (seriesvault.win – TV Series that we all love)
- searched in-site -> https://seriesvault.win/?s=Thunderbolts+2025
- no matching result link
- clicked 0 candidate button(s)

### solidaritycinema.com — nothing (files 0, hubs 0, candidates 0)
- opened https://www.solidaritycinema.com/ -> https://www.solidaritycinema.com/ (Solidarity Cinema)
- no search box found
- no matching result link
- clicked 1 candidate button(s)

### tvsboy.com — nothing (files 0, hubs 0, candidates 0)
- opened https://tvsboy.com/ -> https://tvsboy.com/ (TVSBoy.com – Your favorite TV series. Download for free. Eve)
- no search box found
- no matching result link
- clicked 1 candidate button(s)

### tvshows4mobile.org — nothing (files 0, hubs 0, candidates 0)
- opened https://tvshows4mobile.org/ -> https://tvshows4mobile.org/ (tvshows4mobile.org | 525: SSL handshake failed)
- no search box found
- no matching result link
- clicked 0 candidate button(s)

### willowmovies.com — nothing (files 0, hubs 0, candidates 0)
- opened https://willowmovies.com/ -> https://willowmovies.com/ (Willow – movies and shows)
- no search box found
- no matching result link
- clicked 0 candidate button(s)
