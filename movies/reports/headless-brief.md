# Brief for headless source sweeps

Read this before touching any site. It encodes what has already been proven, so you
spend your time on the unknown parts.

## Absolute rule: no browser

**Do not launch Chrome, Chromium, Playwright, Puppeteer, Selenium, or any headless
driver.** Not once, not "just to check". The user has explicitly forbidden it after a
batch job spawned hundreds of windows. If a site cannot be done with plain HTTP, mark it
`NO_BROWSER_PATH`, write down the exact blocker, and move on. A precise blocker is a
successful outcome.

Allowed: `curl_cffi` (installed in `/Users/thegt/netflix-downloader/.venv/bin/python`),
plain `requests`/`httpx`, static page parsing, hand-walked redirect chains, manual cookie
handling, JSON APIs.

## Other hard constraints

- No torrents / P2P / magnet links, ever.
- No logins, no accounts, no paid services, no paid captcha solvers.
- Never download a whole film. Fetch 2-4 MiB with `stream=True`, break early, close the
  connection. Some hosts ignore `Range` and stream the whole file - always early-break.
- Container check: Matroska = magic `1a45dfa3`, MP4 = `ftyp` at offset 4.

## What is already proven - reuse it, do not rebuild it

Read `/Users/thegt/netflix-downloader/reports/SOURCES.md` first. Summary:

| chain | module | note |
|---|---|---|
| HubCloud drive page -> signed R2 URL | `scripts/hubcloud.py` | `resolve(url)` returns `.as_dict()` |
| GDFlix (`gdlink.dev` / `gdflix.vip`) | `scripts/gdflix.py` | `resolve(fid)`; empty `action_token` |
| UHDMovies hidden-form gate | `scripts/uhdmovies.py` | `search` / `files` / `resolve` |
| greenmotors cipher | `scripts/gmdecrypt.py` | `decode(blob)`, `decode_page(url)` |

Notes that save hours:

- Many Indian DDL sites are **skins over the same stacks**: `vcloud` / `hubcloud` /
  `gdflix` / `driveseed` / `hubdrive`. When you see one of those hosts in a page, the
  resolution is a solved problem - just extract the link and call the existing module.
- `domains.json` (repo root) is a live registry of 25 current domains. Sites that "do not
  resolve" are usually on a rotated domain. Use the registry before concluding a site is
  dead.
- WordPress mirrors expose `/wp-json/wp/v2/posts?per_page=100&page=N&_fields=id,title,link,date`
  for full enumeration and `/wp-json/wp/v2/search?search=` for live search. Try
  `/wp-json/` before you try to scrape HTML.
- Laravel/Next.js sites often publish `/sitemap.xml` (possibly an index of sub-sitemaps);
  that is a free catalogue and usually beats guessing slugs.
- `curl_cffi` with `impersonate="chrome"` beats most Cloudflare *bot-checks*. It does not
  beat a managed interactive challenge - that is a `NO_BROWSER_PATH`.

## Deliverable format

Write ONE report file per site under `reports/`, named `reports/<site>.md`, and **append
to it after each site you finish** - do not save everything for the end, because if you
run out of context the findings are lost. Required content per site:

1. Verdict: `WORKS` / `PARTIAL` / `NO_BROWSER_PATH` / `DEAD` / `NOT_A_SOURCE`.
2. The chain, hop by hop, with HTTP status codes.
3. Byte verification: how many bytes read, magic hex, content-type, total size.
4. Speed from this machine in MiB/s (state that it is a laptop figure).
5. The exact blocker, verbatim (status + body snippet) if it failed.

If a site works, also write `scripts/site_<name>.py` with `search()` / `resolve()` and a
CLI. Keep it minimal and working over complete and elegant.

Report the path of each file you write as you go.
