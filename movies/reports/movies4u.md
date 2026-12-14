# Movies4u — live again at `movies4u.one`; clean 4-hop chain to a fresh Google URL

Verdict: **WORKS**. No browser, no captcha, no login on the working route.

The registry value was a placeholder (`https://www.google.com`). The real live domain is
**`https://movies4u.one`** — a DataLifeEngine DDL site, same family as the other Indian
DDL sources. Working code: `scripts/site_movies4u.py`.

## 0. Which domain (the registry was right to be suspicious)

| candidate | status |
|---|---|
| **movies4u.one** | **200, live, real DDL site** — `Movies4u \| Download 480p Movies, 720p Movies, 1080p Movies, 2160p 4K UHD Movies`. This is the source. |
| movies4u.shop | 200 but a *different* site — a 246-URL portal/directory (`Latest HD Movies & Web Series Online`), no per-film file links |
| movies4u.cfd | 200 but a 123movies **clone skin** (`123Movie - Watch HD Movies Online Free`), separate operation |
| movies4u.best | **DEAD — `Could not resolve host`.** It is the canonical host baked into `movies4u.one`'s `sitemap.xml` (13,500 of 13,500 `<loc>` entries point at it), so that sitemap is stale: it enumerates 13.5k real URLs on a dead host |
| movies4u.com | 523 (Cloudflare, origin unreachable) |
| movies4u.top | 403 managed challenge ("Just a moment…") |
| movies4u.co | 200, **unrelated** (parked plumbing site) |

`movies4u.one` serves `index.php?do=opensearch`, `/rss.xml`, and numeric post ids
(`/<id>-<slug>.html`) — a stock DLE install, so the usual DLE surface works.

## 1. Chain, hop by hop

```
GET https://movies4u.one/20699-secret-of-kalinga-2026-hindi-dual-audio-webdl-720p-480p-1080p.html
                                                    200  67,701 B
    -> 3x <a href="https://nexdrive.help/genxfm<19digits>/">
GET https://nexdrive.help/genxfm672110475390752/    200  5,283 B
    -> title "Secret of Kalinga 2026 Hindi Dual Audio WEB-DL 480p 424MB - NextDrive"
    -> <a href="https://fast-dl.one/dl/503bcf">  ⚡ G-Direct [Instant]
    -> <a href="https://vgmlinks.live/577b1d7338be">  ⚡ VGMLINKS [G-Drive]   (captcha - see §4)
GET https://fast-dl.one/dl/503bcf                   200  6,856 B
    -> <a id="download-button" href="dl.php?code=503bcf&secret=LmZ...ZGI">   (RELATIVE to /dl/)
GET https://fast-dl.one/dl/dl.php?code=…&secret=…   302  0 B
    Location: https://video-downloads.googleusercontent.com/ADGPM2nR4EsjugEx…
GET <that google URL>                               200  video/mkv
```

Four hops after the movie page, all plain GETs, no cookie handshake and no form at all.
`nexdrive.help` is a pure static lander (no `<form>`, no `<input>`, no JS) that prints the
filename/size and the two buttons — the size in its title (`424MB`) matches the real
`Content-Length` exactly, so it is a good pre-flight check.

**The one trap in this chain:** the download button's href is `dl.php?code=…` and must be
resolved against the landing path `/dl/503bcf`, i.e. the correct target is
`https://fast-dl.one/dl/dl.php?…`. Resolving it against the origin root
(`https://fast-dl.one/dl.php?…`) returns a **`404` with a 1,547-byte HTML error page**,
which looks exactly like a dead token and will make you write the site off. It is not:
the `/dl/` form answers `302` every time.

## 2. Byte verification (two files, two titles)

| title | bytes read | magic | mime | total | speed (laptop) |
|---|---|---|---|---|---|
| Secret of Kalinga 2026 480p | 3,145,728 | `1a45dfa3a34286810142f781` (Matroska) | `video/mkv` | 445,383,648 (424 MB) | 0.95 MiB/s |
| Mr And Mrs Grey 2026 1080p | 3,145,728 | `1a45dfa3a34286810142f781` (Matroska) | `video/mkv` | 1,872,481,484 (1.8 GB) | 1.04 MiB/s |

Both with `stream=True`, break at 3 MiB, `close()`. Speed is a laptop figure (single
stream); the runners do ~190 MiB/s aggregate.

**Range is ignored** on the Google host: a `Range: bytes=0-4194303` request returns
`200` with no `Content-Range`, so there is no resume and you must break early or you pull
the whole film. (`HEAD` does work and returns the true `content-length`, which is the
cheap way to size-check without downloading.)

## 3. Quality ladder (per-title, real)

Each title page carries **three** `nexdrive.help` links, one per quality, each with its
own `fast-dl` code. Verified on *Mr And Mrs Grey 2026*:

| link | label | file |
|---|---|---|
| `genxfm190551558717149` | 480p 370MB | `content-length 384,424,358` (366 MB) |
| `genxfm156554863019357` | 720p 1GB | `content-length 1,051,245,526` (1.0 GB) |
| `genxfm297083491908399` | 1080p 1.8GB | `content-length 1,872,481,484` (1.8 GB) |

So pick quality by the *lander's* `<title>` text, not by link order.

## 4. The route you should not take

`vgmlinks.live` ("VGMLINKS [G-Drive]") is **captcha-gated**, and this is the plain
evidence, from the page source:

```html
data-sitekey="6LfkCeQpAAAAACc7foj08y4fCV-b2bHXE7_oJcvA"   <!-- reCAPTCHA -->
data-sitekey="0x4AAAAAAAz5xSEjL8wBR0Oz"                 <!-- Cloudflare Turnstile -->
… "Please verify that you are human. --> Click to verify"
```

No ajax/nonce/meta endpoint is exposed to walk around it, and captcha services are
excluded by requirement. **Use the fast-dl route instead — it needs nothing.**

First contact with `fast-dl.one` did serve a Cloudflare "Just a moment…" 403; on a session
that has already loaded the landing page the `dl.php` hop is a clean `302`. Keep one
session for lander → `dl.php` and it is consistent.

## 5. Catalogue and search

| question | answer |
|---|---|
| search | `GET /index.php?do=search&subaction=search&story=<query>` → **200**, 30 results (no token, no auth). `/?s=<query>` also works. |
| pagination | **works**: `?…&cstart=30`, `&page=2`, and `/category/page/2/`. Verified `bollywood-movies` page 1 → ids `20698,20694,…`, page 2 → `20537,20514,…` (clean 30-per-page windows). |
| browse | category paths `/bollywood-movies/`, `/hollywood-movies/`, `/telugu-movies-free-download/`, `/dual-audio-hindi-english-movies/` … |
| sitemap | `/sitemap.xml` **200, 2,336,962 B, 13,500 URLs** — but every `<loc>` is `https://movies4u.best/…` and that host does not resolve. Treat it as a *slug shape reference*, not a live index. |
| rss | `/rss.xml` **200**, 7,978 B — newest posts, good for freshness checks |
| opensearch | `/index.php?do=opensearch` 200, 994 B — advertises the `story=` search template |
| numeric ids | sequential (`20682…20704` on the front page), so `/<id>-<slug>.html` is guessable only if you know the slug; the id alone 404s |

**Enumerability: good.** Search + category pagination + RSS cover the catalogue without
any guessing. The one thing to fix in the registry is the host (`movies4u.one`), and the
one thing to ignore is `.best` in the sitemap.

## 6. Notes for the runner

- The minted Google URL is **bound to the IP + session that minted it** (same as GDFlix,
  see `SOURCES.md` §2). Mint inside the runner job — minting on the laptop then
  downloading on a runner gives `HTTP 400`.
- The mint is a plain `302` with no body, so it is trivially re-minted per attempt; the
  `secret` in the landing page was still valid on repeat requests within the session.
- No `/wp-json/` here (it is DLE, not WordPress): `/wp-json/` returns the 76 KB HTML front
  page, so do not be fooled into thinking it is a REST route.

## 7. Second chain shape — some posts skip `nexdrive` entirely

Not every post routes through `nexdrive.help`. `/3451-maarrich-2022-hindi-movie-pre-dvdrip-720p-480p.html`
puts the `fast-dl` buttons **straight on the film page**, three codes plus three
`vgmlinks.lol` mirrors, with the size in the anchor text and no lander hop at all:

```
GET https://movies4u.one/3451-maarrich-2022-hindi-movie-pre-dvdrip-720p-480p.html   200 (68,982 B)
    "Click Here To Download [ 2.5 GB]"   https://fast-dl.lol/dl/36dcc1
    "Click Here To Download [ 900 MB]"   https://fast-dl.lol/dl/4b499c
    "Click Here To Download [ 364 MB]"   https://fast-dl.lol/dl/6f4452
    "Click Here To Download [ 2 Gb]"     https://fast-dl.lol/bb/48746a     (batch / pkgs)
    mirrors                              https://vgmlinks.lol/<hex>  x3     (Turnstile)
GET https://fast-dl.lol/dl/4b499c                                                   200 (6,407 B)
    -> href="dl.php?code=4b499c&secret=LmY4MmFk…"     same relative-to-/dl/ rule
GET https://fast-dl.lol/dl/dl.php?code=4b499c&secret=…                              302
    -> https://video-downloads.googleusercontent.com/ADGPM2muezgF3M1XTfnaRF5FDzK…
GET <that URL>                                                                      200  video/mkv
```

Verification of that file:

| bytes read | magic | mime | total | speed (laptop) |
|---|---|---|---|---|
| 3,161,260 | `1a45dfa3a34286810142f781` (Matroska) | `video/mkv` | **900,287,744** | 0.82 MiB/s |

Note the host changed from `fast-dl.one` to **`fast-dl.lol`** between the two posts — the
script now accepts both (`FASTDL = fast-dl\.(?:one|lol)`) and derives the mint origin from
the button URL instead of hard-coding `fast-dl.one`. Cross-check worth knowing: this exact
`900,287,744`-byte file is the same 720p encode offered by rtally (`pixeldrain`, §rtally)
and by HindMoviez' GDShine entry, so three independent sites agree on the bytes.

Because this variant labels buttons by size only, `--quality 720` cannot string-match a
resolution; `chain` falls back to a **size rank** (largest = 1080, middle = 720, smallest
= 480) when no label contains the requested quality.

