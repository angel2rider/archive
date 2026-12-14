# MultiMovies — `m1.multimovies.bar`

**Verdict: NOT_A_SOURCE** (streaming-only; there is no download surface at all)
Checked 2026-12-13. No script written — there is nothing to resolve.

## What it is

An Astro/SSR **streaming player**: film and episode pages carry only third-party
**embed/player** iframes. There is no file host anywhere in the markup, no
`hubcloud`/`gdflix`/`driveseed`/`vcloud`/`workers.dev` button, no `?sid=` gate, and
the string "download" does not appear on any page tested.

## Evidence

| # | probe | status | result |
|---|---|---|---|
| 1 | `GET https://m1.multimovies.bar/` | **200** (152 KB) | 93 `image.tmdb.org` poster refs, 12 self-links, **0** outbound file hosts |
| 1b | `GET /wp-json/wp/v2/search` , `/wp-json/` | **404** | not WordPress (no REST, no `wp-*` paths) |
| 2 | `GET /search?q=maarrich` | **200** (37 KB) | hits → `/movie/maarrich-6995` |
| 3 | `GET https://m1.multimovies.bar/movie/maarrich-6995` | **200** (63 KB) | outbound hosts are **players only**: `www.moviesnexus.fun`, `streams.theneozen.com`, `hdplay4u.tv`, `embed.vidrift.net`, `vidout.pages.dev`, `vidbolt.xyz`. `grep -i download` → **0 matches** |
| 4 | `GET https://m1.multimovies.bar/sitemap.xml` | **200** | 10 sub-sitemaps: `sitemap-pages` (87), `sitemap-titles-1..2` (10,000 + 743), `sitemap-episodes-1..7` (10,000 each) |
| 5 | scan of all URL sets fetched (~40k URLs) | — | **0** URLs containing `download` |
| 6 | `GET https://m1.multimovies.bar/series/my-dress-up-darling-18/season/1/episode/1` | **200** (102 KB) | no file host; `download` → **0 matches**; only a YouTube trailer iframe |

The whole catalogue is reachable and free (`/movie/<slug>-<id>`,
`/series/<slug>/season/<n>/episode/<n>`) — it is a fine **index** for what exists, but it
resolves nothing.

## Blocker string (verbatim)

Not a block — an absence. The movie page's complete set of non-TMDB outbound hosts is:

```
https://www.moviesnexus.fun  https://streams.theneozen.com  https://hdplay4u.tv
https://embed.vidrift.net    https://vidout.pages.dev        https://vidbolt.xyz
```

All six are HTML players. Recovering bytes from them would mean reverse-engineering a
streaming player (segmenting, keys, ad gates) — a different project from "headless
downloadable link", and out of scope here.

## Recommendation

Drop MultiMovies from the `sites` table, or keep it as a **title-index** source only
(it has a clean public sitemap of ~20.7k titles and ~70k episodes, which is cheap and
legal to read). Do not schedule it as a download source.
