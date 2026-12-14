# Catalogue coverage — full release-catalogue indexing

Swept: 2026-12-13. Host: laptop, `curl_cffi 0.17.1` (`impersonate="chrome"`), **no browser used at
any point**. All crawling is HTML/JSON index only — no media bytes were fetched.

Code: [`scripts/index_sources.py`](../scripts/index_sources.py) (one enumerator per source, same
`put()` write path). Matcher reused unchanged: [`scripts/coverage.py`](../scripts/coverage.py).

## Headline

| metric | before | after |
|---|---|---|
| films matcheable from some index | **6,959 / 21,760 (32.0%)** | **12,202 / 21,760 (56.1%)** |
| rows in `src_catalogue` | 27,956 | 235,619 |
| rows carrying a year (only those can match) | 25,984 | 218,011 |
| films that already have a resolved link | 651 (3.0%) | 651 (3.0%) |

**Union coverage: 12,202 of 21,760 = 56.1%** (up 24.1 points / +5,243 films).

An exact `(name, year)` match alone accounts for 11,192 of these; the remaining 1,010 come from
`coverage.py`'s fuzzy fallback. The 651 resolved links are untouched — indexing does not resolve.

## Per-source table

"Films matched" is what `coverage.py` attributes to the source. Rows indexed = rows this sweep
wrote; `vegamoviez` and `movies4u` were **not re-crawled or rewritten** (their rows are as found).

| source | endpoint used | rows indexed | films matched |
|---|---|---:|---:|
| hdhub4u | Typesense proxy, `q=*` | 14,802 | 5,862 |
| skymovies | `/search.php?search=<char>&cat=All` sweep | 60,000 (capped from **97,553**) | 11,869 |
| moviesmod | `sitemap.xml` → 26 post-sitemaps | 22,364 | 9,686 |
| hindmoviez | WP REST `/wp-json/wp/v2/posts` | 20,453 | 9,520 |
| mlsbd | WP REST `/wp-json/wp/v2/posts` | 36,850 | 7,587 |
| bollyflix | WP REST `/wp-json/wp/v2/posts` | 17,703 | 6,469 |
| moviesdrive | WP REST `/wp-json/wp/v2/posts` | 9,933 | 3,862 |
| rogmovies | WP REST `/wp-json/wp/v2/posts` | 8,022 | 577 |
| dudefilms | WP REST `/wp-json/wp/v2/posts` | 5,142 | 1,556 |
| rtally | Sanity API `o38ds5mw/api/…/data/query/rtally` | 11,826 | 3,516 |
| toonstream | `/home?page=N` listing walk | 568 | 0 |
| fibwatch | — (see blockers) | 0 | 0 |
| vegamoviez | *unchanged* (sitemap crawl) | 14,458 | 3,461 |
| movies4u | *unchanged* (sitemap slugs) | 13,498 | 20 |
| hblinks | *pre-existing table* | — | 13,394 |
| lightdl | *pre-existing table* | — | 146 |
| ms_movies | *pre-existing table* | — | 1 |

**The per-source column does not sum to the union and is order-dependent.** `coverage.py`'s fuzzy
fallback breaks on the first source that satisfies it, and it iterates the index in insertion order,
so a film matched by five sources is credited to whichever is read first. Evidence: `movies4u` has
**0** exact `(name, year)` matches but is credited 20 fuzzy ones, and `hblinks` (3,385 exact) is
credited 13,394. Treat the union — not this column — as the coverage figure.

## Coverage by decade

| decade | before | after | |
|---|---:|---:|---|
| 1900s | 0/4 | 2/4 | 50.0% |
| 1910s | 2/9 | 2/9 | 22.2% |
| 1920s | 0/53 | 14/53 | 26.4% |
| 1930s | 3/189 | 27/189 | 14.3% |
| 1940s | 8/284 | 47/284 | 16.5% |
| 1950s | 17/385 | 97/385 | 25.2% |
| 1960s | 31/538 | 118/538 | 21.9% |
| 1970s | 78/732 | 224/732 | 30.6% |
| 1980s | 192/1294 | 489/1294 | 37.8% |
| 1990s | 461/1858 | 1,138/1858 | 61.2% |
| 2000s | 1,085/3095 | 1,797/3095 | 58.1% |
| 2010s | 1,930/5504 | 3,281/5504 | 59.6% |
| 2020s | 3,151/7798 | 4,963/7798 | 63.6% |
| 2040s | 1/2 | 2/2 | 100% |
| 2070s | 0/1 | 1/1 | 100% |

The 2040s/2070s rows are bad years in our own `movies` titles (a `2049`-style title parsed as a
release year), not a source problem. The remaining gap is concentrated in pre-1990 cinema: the DDL
sources are overwhelmingly 2000s+ releases.

## Sources that could NOT be enumerated

**fibwatch** — no sitemap and no usable search. Verbatim:

```
GET https://fibwatch.art/sitemap.xml        -> 404 text/html
   '<html> <head><title>404 Not Found</title></head> <body> <center><h1>404 Not Found</h1></center> <hr><center>nginx</cente'
GET https://fibwatch.art/wp-sitemap.xml     -> 404 text/html; charset=UTF-8
   '<!DOCTYPE html> <html id="html" lang="en"> <head> <script>(function(s){s.dataset.zone='8605300',s.src='https://al5sm.com'
GET https://fibwatch.art/sitemap_index.xml  -> 404 text/html
   '<html> <head><title>404 Not Found</title></head> <body> <center><h1>404 Not Found</h1></center> <hr><center>nginx</cente'
GET https://fibwatch.art/search?keyword=a   -> 403 text/html (5,794 B, Cloudflare bot check)
```

`/search?keyword=<q>` returned `200` for the earlier per-film sweep documented in
[fibwatch.md](fibwatch.md); it is `403` on this host now, so even a letter sweep is closed. Recorded
and skipped, as instructed.

No other source was left unenumerated. `toonstream`'s search (`GET /search/all?q=`) is **not**
enumerable — `q=*` and single letters return `{"count":0,...}` and real-word queries cap at 6 hits —
but its listing walk works, so it is indexed.

## Method notes / traps dodged

- **Every paginated endpoint was proven to differ between page 1 and 2 before being trusted.**
  Typesense `q=*` returns `found=14802` and page 2 carries different ids (`201780` vs `199614`).
  The WP REST enumerators are guarded in `wp_rest()`: a source whose page 2 returns page 1's ids
  raises instead of writing junk — this is exactly the `vegamoviez` REST failure, and `vegamoviez`
  remains on its sitemap crawl.
- **hdhub4u Typesense** needs only `x-typesense-api-key: xyz` plus `Referer`/`Origin` of the site.
  `q=*` enumerates the full 14,802 documents (60 pages × 250); no per-letter/per-year sweep needed.
- **skymovies**: the documented `/sitemap.xml` is a flat urlset but only ~154 of its 500 `<loc>`s are
  `/movie/` pages — the rest are `index.php?dir=…&sort=A` taxonomy links. The real catalogue (97,553
  releases) is behind `/search.php?search=<char>&cat=All`, a LIKE query that dumps 10k–70k anchors
  per letter; 36 single-character sweeps cover it in ~45 s. Capped at 60,000 rows per the rule, with
  year-bearing rows (the only matchable ones) kept first, and sorted so the same 60k survive on
  re-run.
- **moviesmod**: REST and `?s=` are Cloudflare 403 as documented; the Yoast sitemap index now has 26
  post-sitemaps (22,364 posts). Its sitemap carries slugs only, so titles come from slugs and ~78%
  yield a year — the other 22% are stored with `NULL` year and can never match.
- **rtally**: `/sitemap.xml` is 94 category pages, no search endpoint. Its Sanity project/dataset
  leaks in `cdn.sanity.io/images/<project>/<dataset>/…`, giving a public GROQ query:
  `count(*[_type=="movie"])` = 11,819. The year is a reference (`year[]->title`), so it is folded
  into the stored title so the matcher sees it.
- **Titles**: HTML entities unescaped (twice — the WP titles are double-encoded), tags and `Download `
  prefixes stripped, and the title is **trimmed at its release year** (`… (2016) Hindi 480p [4.5GB]`
  → `… (2016)`). That trim was necessary: the leftover size/quality tokens defeated the matcher's
  name overlap, and it alone moved rogmovies 3 → 577 and dudefilms 126 → 1,556. Parenthesised years
  win over inline digits, so `1917 (2019)` is 2019 and `Blade Runner 2049 (2017)` is 2017.
- Caps honoured: 60,000 rows/source, 15 min/source budget, 30–45 s timeouts, 3 retries. No source
  hit its time budget; only `skymovies` hit the row cap.

## Reproduce

```bash
.venv/bin/python scripts/index_sources.py --hdhub4u --skymovies --moviesmod --rtally \
        --hindmoviez --rogmovies --bollyflix --dudefilms --mlsbd --moviesdrive --toonstream
.venv/bin/python scripts/index_sources.py --fibwatch    # prints the blocker verbatim
.venv/bin/python scripts/coverage.py --by-decade
```
