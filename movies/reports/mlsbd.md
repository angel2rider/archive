# mlsbd — mlsbd.co

**Verdict: WORKS** (fully headless: WP REST search → wrapper page → GDFlix mint → video bytes)

Swept: 2026-12-13. Laptop, `curl_cffi 0.17.1`. Registry domain: `https://mlsbd.co`.

## Chain, hop by hop

Test: *Avatar: The Last Airbender (2026) S02*, 720p.

| # | hop | detail | status |
|---|---|---|---|
| 1 | `GET /wp-json/wp/v2/search?search=avatar+last+airbender&per_page=10` | title + permalink, **no key, no auth** | `200` |
| 2 | `GET /avatar-the-last-airbender-2026-s02-…-download-watch-online/` | post page | `200` |
| 3 | anchors `https://savelinks.me/view/Ef6fN5b6` ("Download in 720p quality") | 3 wrappers (480/720/1080) | `200` |
| 4 | `GET https://savelinks.me/view/Ef6fN5b6` | "View Links" page | `200` |
| 5 | → `https://gdflix.dev/file/eh7ZzQyRHgC9LxC` (and a FilePress twin) | 1 gdflix + 1 filepress per quality | — |
| 6 | `scripts/gdflix.resolve(fid)` → `POST https://new11.gdflix.io/mfile/<fid>` `action=instant&key=<40hex>&action_token=` | empty token accepted | `200` `{"error":false,"url":"https://video-downloads.googleusercontent.com/…"}` |
| 7 | `GET <googleusercontent URL>` | streams (Range ignored) | `200` |

This is exactly the GDFlix chain already documented in `SOURCES.md` §2 — the site is a
skin over it, so no new resolver was needed. Note it goes *straight* to `gdflix.dev`,
so the `gdlink.dev` redirector rewrite is not involved.

## Byte verification

`scripts/gdflix.probe()` streams and hangs up at 4 MiB (the minted host ignores `Range`):

- **3,161,207 bytes read** of `total=3,814,169,674` (3.55 GiB; post label says 3.6GB ✓)
- magic `1a45dfa3a34286810142f7810142f281` → **Matroska**
- `content-type: application/octet-stream`
- **0.34 MiB/s** from this laptop (laptop figure; runners do ~190 MiB/s aggregate)

Cross-check on the 1080p wrapper (`savelinks.me/view/Hyeugi8j` → `gdflix.dev/file/NPeEq8AivStaaDi`):
`200`, 4.0 MiB read, matroska, `total=8,617,054,588` (8.02 GiB, label 8GB ✓).

## Notes / non-blockers

- **FilePress twin is dead** (as recorded in `SOURCES.md`): `https://new1.filepress.baby/file/6a463d…`
  serves a 1,457-byte "FileBee" JS shell, and the documented `/api/file/<id>` bypass now
  answers `200` with HTML instead of JSON. Irrelevant here — GDFlix carries the same
  release. Do not spend time on it.
- **Minting is IP-bound.** The `video-downloads.googleusercontent.com` URL is valid only
  for the session/IP that minted it (and dies when that file's Google quota is out). Mint
  inside the downloading job, per `SOURCES.md` §2 — do not mint here and fetch on a runner.
- `mlsbd.co/sitemap.xml` → `500 WordPress › Error` (index at `/sitemap_index.xml`); the
  WP REST API makes it irrelevant.
- Catalogue is TV-heavy and episode-level (`S01E25` posts), so titles are noisy —
  the scorer in the module prefers the newest year on a tie.

## Files

- `scripts/site_mlsbd.py` — `search()` / `resolve()` / `page_links()` / `unwrap()`, CLI.
  Reuses `scripts/gdflix.py` unchanged and `scripts/byteverify.py` for proof.

```bash
./.venv/bin/python scripts/site_mlsbd.py search  "avatar last airbender"
./.venv/bin/python scripts/site_mlsbd.py resolve "avatar last airbender" -q 720p
```
