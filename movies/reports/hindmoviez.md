# HindMoviez — `hindmovie.vin` → live domain `hindmovie.im`

**Verdict: PARTIAL — WORKS for web-series / episodes, blocked on movies.**
Verified 2026-12-13 from this laptop. Script: [`scripts/site_hindmoviez.py`](../scripts/site_hindmoviez.py).

## 0. The registry domain is only a door

`https://hindmovie.vin` (the `domains.json` entry) is a **marketing landing page**:
41 KB, no catalogue, `/sitemap.xml` has exactly **one** `<loc>` (`/`), and every CTA is
`https://hindmovie.vin/current.php?redirect=1` →

```
GET https://hindmovie.vin/current.php?redirect=1    302  Location: https://v5.hindmovie.im
```

`https://v5.hindmovie.im` is the real site (WordPress, ~272 internal links, 163 KB film
pages). `WP REST` is fully open there: `/wp-json/wp/v2/search`, `/wp-json/wp/v2/posts`,
`/wp-json/` index, `/sitemap.xml`, and `/?s=` all answer **200** (no Cloudflare challenge).

## 1. Chain, hop by hop (series — the working leg)

| # | hop | status | note |
|---|---|---|---|
| 1 | `GET https://v5.hindmovie.im/wp-json/wp/v2/search?search=Avatar+Seven+Havens&per_page=3` | **200** | `application/json`, `[{id,title,url}]` |
| 1b | `GET /wp-json/wp/v2/posts?per_page=100&page=N&_fields=id,title,link,date` | **200** | full enumeration |
| 2 | `GET https://v5.hindmovie.im/avatar-seven-havens-season-1-english-with-hindi-subtitle-720p-1080p/` | **200** (163 KB) | two `Episode List` buttons → `https://mvlink.blog/web/21573`, `/21574` |
| 3 | `GET https://mvlink.blog/web/21573` | **200** (38 KB) | 13 rows `Episode 01..13` + `Batch Episode (1.52 GB)`, each `https://hshare.lol/?id=<filename>.mkv` (or `.zip`) |
| 4 | `GET https://hshare.lol/?id=Avatar.Seven.Havens.S01E01.720p.10bit.English.Esubs.mkv` | **200 → 200** | 302-equivalent rewrite to `https://hshare.lol/f.php?id=<b64 filings>&key=<unix>&fs=<hex>` (3.2 KB). Three buttons: **GDShine** (`gdshine.org/s/<sid>`), **GDirect** (`gdirect.online/redirect.php?id=<b64>`), **HPage** (`hcloud.ink/redirect.php?url=<base64-of-base64>`) |
| 5 | decode HPage: `base64(url)` → `https://hcloud.ink/direct/index.php?url=<base64(https://my.gone141joshdramain.workers.dev/0:/web/…m mkv)>` | **200** (8.3 KB) | **pure double-base64, no JS, no gate, no cookie** |
| 6 | `GET https://hcloud.ink/direct/index.php?url=…` | **200** | four buttons: `Server 1..4` → `https://<name>.workers.dev/?file=<b64>` (`cvb.cemmaujeyicre-9140`, `md.nuxatrequoujoi-5721`, `abc.mutuyuffouhe-4918`, `abc.teissacraxeiquo-2004`) |
| 7 | `GET https://md.nuxatrequoujoi-5721.workers.dev/?file=…` | **206** | file bytes, `video/x-matroska` |

The only JS on hop 6 is a cosmetic "Fetching File… / Generating Link… / Downloading…"
button-label animation — the hrefs are already server-rendered. The 4 `Server N` hosts are
interchangeable; Server 1/2 answered first time.

## 2. Byte verification

```
status       206  (Range honoured)
content-range: bytes 0-3145727/124342994
bytes_read   3,145,728
magic        1a45dfa3            Matroska
content-type video/x-matroska
total_bytes  124,342,994         (118.6 MiB - a 720p 10-bit episode)
```

Second, independent run (Server 1, `cvb.cemmaujeyicre-9140.workers.dev`) also returned
`206`, `1a45dfa3`, `/124342994`, **1.61 MiB/s** on a single 3 MiB probe.

## 3. Speed

**0.19 - 1.61 MiB/s** across probes (laptop figure; the workers.dev edge is variable,
one probe 3 MiB in 1.87 s = 1.61 MiB/s, another 15.9 s = 0.19 MiB/s). Range works, so a
runner can shard this like any other direct host.

## 4. The movie leg — blocked, exact evidence

Movies take a different publisher button on the same film page:

```
GET https://v5.hindmovie.im/maarrich-2022-hindi-720p-1080p/      200
    -> "Download Links" x2  https://links.joshapp.blog/67166 , /67167
GET https://links.joshapp.blog/67166                             200
    -> "Get Links"  https://boldb.site/?id=Maarrich.2022.720p.CAMRip.Hindi.mkv
GET https://boldb.site/?id=...                                   200 -> /chi.php?id=<b64>&key=<unix>
    -> one host only: "HindFile"  https://gdshine.org/s/u7eCZ_AHFL
```

`hshare.lol/?id=Maarrich.2022.720p.CAMRip.Hindi.mkv` → **404** (`https://hshare.lol/404`),
so the hcloud double-base64 shortcut is **not** available for movies.

GDShine is a Next.js SPA. Public reads work but expose **no download URL**:

```
GET https://gdshine.org/s/u7eCZ_AHFL                200   (HTML shell, next.js, no link)
GET https://gdshine.org/api/share/u7eCZ_AHFL        200   {"file":{...900287744 bytes, video/x-matroska...},"token":{...}} — metadata only
GET https://gdshine.org/api/files/s/u7eCZ_AHFL      200   metadata only
GET https://gdshine.org/api/gp/mirror/u7eCZ_AHFL    200   {"success":true,"data":{"available":false}}
GET https://gdshine.org/api/dbk/has/ca392f15-…      200   {"available":false}
GET https://gdshine.org/api/dbk/link/ca392f15-…     404   {"success":false,"error":"backup server is off"}
```

The share page's own chunk (`/_next/static/chunks/app/s/%5BshortId%5D/page-*.js`) declares
only `/api/dbk/has/`, `/api/dbk/link/`, `/api/gp/mirror/`, `/api/tg/cached/`, `/api/tg/sign/`,
`/api/share/qr/` — i.e. the direct download is resolved by a stateful backend call that is
**off** for this share (`backup server is off`), not by any static URL.

**Blocker string (verbatim):**
`{"success":false,"error":"backup server is off"}` — `GET https://gdshine.org/api/dbk/link/ca392f15-bd82-4828-8857-8601961a0e48`, HTTP **404**.
Secondary: `/api/share/<sid>` returns metadata + token only; no `url`/`downloadUrl` field
exists in any 200 response.

## 5. Notes

* `gdirect.online/redirect.php?id=…` 302s to a relative `index.php?id=…` — it is a
  third mirror of the same hcloud chain and is **not needed** (hcloud.ink already works).
* Dirty detail worth recording: probing `*.workers.dev/?file=…` **without** `stream=True`
  streams the whole file (a 124 MB episode; the first probe pulled 106 MB before the 40 s
  timeout). Always stream + early-break on these hosts — unlike googleusercontent they do
  answer Range, so use `Range: bytes=0-…`.
* `linkskit.xyz` appears in the footer of both `mvlink.blog` and `links.joshapp.blog` — the
  two publisher hops are the same software, and `hshare.lol` / `boldb.site` are its two
  file landing skins.
