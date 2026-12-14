# m4ufree - NO_BROWSER_PATH

**Verdict: `NO_BROWSER_PATH`** (and, more strongly, **not a DDL source at all** - see
"Stronger finding" below). The site is reachable and fully parseable, but it publishes
**no download link on any page**; every server is a JS-built HLS player whose source is
negotiated over a websocket after a JS decrypt. Verified 2026-12-13.

## What does work headlessly (all of this was reached with plain HTTP)

| # | request | status | note |
|---|---|---|---|
| 1 | `GET https://ww5.m4ufree.lat/` | 200 | 39,756 B |
| 2 | `GET /sitemap.xml` | 200 | 267,851 B, **1,909 URLs incl. 1,552 `/watch-<slug>.<code>` film pages** |
| 3 | `GET /search/jawan` | 200 | 47,883 B, `Search Results For: jawan` |
| 4 | `GET /watch-spider-man-brand-new-day-2026.w69te` | 200 | 66,906 B |
| 5 | `POST /ajax` `m4u=<data attr>&_token=<csrf>` | 200 | returns the player `<iframe>` for a server |

The CSRF token is scraped from the page (`_token: '<40 chars>'`) and the four server
handles are `data="<b64-ish>"` attributes on `span.singlemv`. That all works - the site
is not bot-protected.

## The blocker, verbatim

`POST /ajax` answers 200 with nothing but third-party **streaming embeds** - no file host
anywhere in the four:

```html
<div class="containervideo"><iframe src="https://if9.ppzj-youtube.cfd/play/6ac39e2c70322c3b269644dc" ...></iframe></div>
<div class="containervideo"><iframe src="https://abyssplayer.com/?v=aN5H9WJG8" ...></iframe></div>
<div class="containervideo"><iframe src="https://vidsrc.sh/embed/movie/tt22084616" ...></iframe></div>
<div class="containervideo"><iframe src="https://youtube-prime.rpmvip.com/#6wpotp" ...></iframe></div>
```

What each of those actually is:

- `abyssplayer.com` -> **`200 "404 / Take down by DMCA"`**. Dead.
- `vidsrc.sh/embed/movie/<imdb>` -> streaming aggregator (and WebRTC/P2P in places).
  Excluded by the no-P2P requirement regardless.
- `if9.ppzj-youtube.cfd` and `youtube-prime.rpmvip.com` -> jwplayer + **socket.io**.

The jwplayer page has no media URL in its HTML. Its entire config is:

```js
const idfile_enc = "Jm4ygJb5RZb1H9jrTjB4fNun3g/5PvQNBIqu5UaVNfvZsGfvwN/ZMw==";
const DOOMAIN_API = 'https://api-play-9str.ppzj-youtube.cfd/api/getplay';
const socket = io('https://ws.ppzj-youtube.cfd/');
// ...
"sources": [{"type": "hls", "file": playlist}]   // playlist fetched at runtime
```

The real `playlist` is only assigned after a JS decrypt of `idfile_enc` **plus** a
socket.io session. Calling the API directly without that handshake is rejected:

```
POST https://api-play-9str.ppzj-youtube.cfd/api/getplay
  {"idfile": "Jm4ygJb5…"}  ->  200  {"status":"error","msg":"Request not True!"}
  {"idfile": …, "idUser": …} -> 200  {"status":"error","msg":"Request not True!"}
  {"file": …, "idUser": …}   -> 200  {"status":"error","msg":"Request not True!"}
```

`Request not True!` is the server rejecting the missing socket-derived session. Reaching
the playlist requires executing the page's JS and completing the websocket handshake -
that is a browser, which is forbidden.

## Stronger finding: not a DDL source

Even if a browser were allowed, m4ufree would not be a *download* source:

| page | distinct links | download-shaped links | occurrences of "download" |
|---|---|---|---|
| home | 187 | **0** | 0 |
| watch page | 271 | **0** | 1 (inside the meta description text) |
| search | 251 | **0** | 0 |

The one "download" on the watch page is prose in the SEO meta description
(`"...watch ... complete movie, download ..."`), not an anchor. There is no HubCloud /
vcloud / GDFlix / GDrive / driveseed hop to reuse. The output of this site is an HLS
stream, which is not a file link and does not fit the catalogue's `direct_url` model.

## Recommendation

Drop m4ufree from the source list. It is a **streaming site**, not a DDL site - the
`domains.json` grouping with the vcloud/hubcloud cluster is a false association. The
other five members of this cluster all hand out real signed object URLs; this one does
not and cannot without a browser, and even then would only yield a playlist.

No `scripts/site_m4ufree.py` was written: there is no download to resolve.
The catalogue enumeration (`/sitemap.xml`, 1,552 watch pages) is noted above in case the
title list is ever useful, but it would add no links.
