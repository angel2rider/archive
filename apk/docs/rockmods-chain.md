# rockmods.net → zdrive.to — direct APK chain

**Status: SOLVED and shipped** as `apk/scripts/rockmodsdl.py` (stdlib only, no browser,
no JS). Verified end to end on 2026-12-13: Telegram v12.10.0 resolved to a signed CDN
link, `HTTP 200`, `Content-Range: bytes 0-0/73536482` (70.13 MiB),
`application/vnd.android.package-archive`, `accept-ranges: bytes`.

The chain was reverse-engineered from five obfuscated scripts *and then* exercised
live; every gate below is a measured fact, not a guess.

---

## 1. Site layer (rockmods.net)

- Next.js App Router behind Cloudflare; pages ship as RSC flight payload
  (`self.__next_f.push`). **No `__NEXT_DATA__`** — but everything needed is in
  server-rendered HTML.
- **Apex redirects.** `https://rockmods.net/*` → 301 → `https://www.rockmods.net/*`.
  A client that does not follow the redirect gets a 167-byte stub with no content.
  Pin the `www.` host.
- URL forms:
  - Post: `/apps/<slug>`, `/games/<slug>`
  - Listings: `/apps?sort=updated`, `/apps?page=N`, `/categories`, `/site-map`
  - Search: `/search?q=<query>`
  - Download: `/download/<slug>?version=<ver>`
- **Slugs are `<app>-mod-apk`**, not the bare app name. `/apps/telegram` is a 404;
  the post is `/apps/telegram-mod-apk`. Resolve by search, never by guessing.
- App page (~188 KB): `<title>Name MOD APK v<ver> (features) - RockMods</title>`,
  `<h1>` with the same name, and one anchor per release
  `/download/<slug>?version=<ver>`, newest first. **One post carries the whole
  version history** (Telegram: 13.0.2 · 12.10.0 · 12.9.1 · 12.8.3 · 12.8.2 · 12.7.3);
  there is no separate "old version" post.
- Download page (~66 KB): "Choose your download link:" then one
  `<a href="/file/<tok>">` per variant. Anchor order is **href first, then class**,
  so a parser must not assume attribute order. Each card carries a label
  (`Normal Varient` / `Anti Varient` / `Normal + Anti (Switchable)`, sometimes
  prefixed `Default -` / `Cloned -`), an arch badge (`Arm + Arm64`, `Armv7`,
  `Arm64`) and a size baked in as `70.0<!-- --> MB` — a naive `\s*MB` regex
  fails on the SSR comment marker.
- `GET /file/<tok>` → `302` → `https://zdrive.to/<sharedId>`. The token is
  ~32 chars of `[A-Za-z0-9_-]` and re-resolves on every hit (the "15 minutes,
  one-time use" warning applies to the **generated CDN link**, not this token).
- Search returns **alt-text titles only**: the card body is literally "View Details",
  and the app name lives in `<img alt="...">`. Ranking on card text scores 0.

## 2. zdrive.to chain — measured, 7 stages, 3 × 10 s counters

| # | Request | Result |
|---|---------|--------|
| 0 | `GET /<id>` | 200; sets `XSRF-TOKEN`, `zincdrive_user_session`; hidden `#zdForm` + `<meta name="csrf-token">` |
| 1 | `POST /<id>` form: `_token`=<meta>, `blocked=0`, `referer=`, `ec=` | 200, "Choose Download Type" page with `#freeBtn` (~38 KB) |
| 2 | `POST /<id>/gateway/proceed`, `X-CSRF-TOKEN`=<meta of 1>, no body | `{"redirect_url":"/<id>/file","popup_url":null}` |
| 3 | `GET /<id>/file` | `#down_1Form` (p=down_1, method=free, `_dlt`, `_token`) + `#zd-download-config` (`counter_time: 10`) |
| 4 | wait 10 s → `POST /<id>/file` #down_1 | `#down_2Form` with **new** `_dlt` + `_token` |
| 5 | wait 10 s → `POST /<id>/file` #down_2 | final page: `.btn-download` + fresh config token |
| 6 | wait 10 s → `POST /<id>/file/generate`, body `_dlt`=<final config token>, headers `X-CSRF-TOKEN`=<final meta>, `X-Requested-With: XMLHttpRequest` | `{"download_link":"…","error":null}` |
| 7 | `GET <download_link>` | 302 → `https://s1.zincdrive.com/download/uploads/users/<u>/<file>.apk?token=…&expires=…` → 200, APK |

- Tokens rotate server-side at **every** stage; a form must be posted with values
  from the page that rendered it. Nothing survives a cached copy.
- The generate URL is rebuilt from the **config's** id, not the URL's:
  `https://zdrive.to/<config.id>/file/generate`. It matched the share id in every
  test, but the config is the authority.
- No cookies are needed on the CDN hop — the signed URL is self-contained.
- `download_link` expiration = capture time + 15:00 min, signed
  (`signature=`), filename percent-encoded `+ ` as `%20`.
- Some products skip stage 2: stage 1 already returns `#down_1Form`. The driver
  detects both shapes rather than assuming the gateway.

### Decoded from the obfuscated JS (for reference)

Served from `https://zincdrive.com/themes/basic/assets/js/`, all
javascript-obfuscator (base64 array + rotation):

| Script | Decoder offset | Rotation | Responsibility |
|---|---|---|---|
| `app.obf.js` (~54 KB) | 0x114 | 372 | counters, `.download-file-link` handler → `/file/generate`, sets `data-url`, removes `disabled`, redirects |
| `download/config.obf.js` | 0x1e5 | 9 | `window.downloadConfig = JSON.parse(#zd-download-config)` |
| `download/mount.obf.js` | 0x157 | 6 | clones `<template id="2pFQKyUBCanr">` into `[data-zd-mount]` |
| `download/gateway.obf.js` | 0x17e | 36 | `startFreeDownload()` → gateway/proceed |
| `download/adb-check.obf.js` | — | — | fills meta token + `blocked` flag, submits `#zdForm` |

Obfuscated string keys worth remembering: `/file/generate` = `clwYu`,
`download_link` = `'download_l' + 'ink'`, anchor attr = `data-url`,
class removed = `disabled`.

## 3. Tool

`apk/scripts/rockmodsdl.py` — mirrors `an1dl.py` conventions (docstring, dataclasses,
HEAD verification, polite sleeps, `--json`):

    python3 apk/scripts/rockmodsdl.py telegram                 # search, resolve best post
    python3 apk/scripts/rockmodsdl.py 12.10.0 telegram         # version-qualified
    python3 apk/scripts/rockmodsdl.py --find telegram          # ranked hits only
    python3 apk/scripts/rockmodsdl.py --search telegram        # site order, unranked
    python3 apk/scripts/rockmodsdl.py telegram --versions      # every version + variant counts
    python3 apk/scripts/rockmodsdl.py telegram --variants      # sibling posts (other mods)
    python3 apk/scripts/rockmodsdl.py telegram --all --verify  # all 3 variants, HEAD each
    python3 apk/scripts/rockmodsdl.py telegram --download downloads/
    python3 apk/scripts/rockmodsdl.py --list apps:updated --pages 1-3

Cost: one variant = 30 s of enforced counters + ~8 requests. `--all` on a 6-variant
post is ~3 min. `--fast` exists but skips the counters and is expected to fail —
it only proves the request shapes.

### Ranking

Site order is **not** relevance (the canonical Telegram mod ranks 5th for
`telegram`). `find()` strips versions/MOD tags, then scores by query coverage
weighted with slug segment matches, after removing feature parentheticals so that
`Telegram (Premium)(Anti-Delete)(Extra Features)` collapses to `Telegram`:

    telegram → 1. Telegram (Premium)(Anti-Delete)(Extra Features)   [100.0]
               2. Telegram Web (Premium)(Extra Features)            [ 99.0]
               3. EchoGram - Telegram Player (…)

## 4. Search coverage — an honest limit

`/search?q=` is a card list over post titles/alt text, and the catalogue is small.
Measured: `telegram` → 9 cards, `music` → 28, `capcut` → 1, **`spotify` → 0 cards**
(confirmed against the raw HTML, not just the tool). So "no hits" means the app is
not on this site, not that the query was wrong. Use `--list apps:updated` +
`/site-map` for discovery.

## 5. Environment quirks

- The session tool layer rewrites the literal identifier `csrf0` (and similar) to
  random `SI_SECRET_TOKEN_*` text in file writes and tool parameters, which turns
  into a runtime `NameError`. **Do not use `csrf`-shaped identifiers in code.**
  The tool uses `tok` / `tok_f` / `meta_tok()`.
- Chrome CDP was needed only to *discover* this chain; it is not needed to run it.
  `/tmp/zflow3.py` (the exploratory driver) and `/tmp/deob2.js` (the generic
  deobfuscator: offsets 0x114/0x1e5/0x157/0x17e, rotations 372/9/6/36) are
  reproducible from this doc and intentionally not committed.
