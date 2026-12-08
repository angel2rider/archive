# Netflix & HDHub4u Downloaders for macOS

Two separate tools in one folder:

- **Netflix** — 4K downloads with cookie-based authentication
- **HDHub4u** — skips every timer/redirect on movie pages and resolves the final direct links
- **HDHub Agent** — *just say the movie name or IMDb id* and get direct links; JSON CLI + HTTP API for apps and AI agents
- **hdtui** — a Rust TUI with interactive menus over all of the above

---

## hdtui (Rust interactive menu tool)

`hdtui/` is a **fully standalone Rust binary** — the entire bypass chain
(domain probing, site search, IMDb resolution, hubdrive → hubcloud → gamerxyt
unwinding, hblinks archive fallback, mirror-split aria2c downloads) is ported
natively (`src/agent.rs`). No Python, no pip: the binary plus optional aria2c
is all a machine needs.

```bash
cd /Users/thegt/netflix-downloader/hdtui
cargo run --release          # or build once: cargo build --release
./target/release/hdtui
```

A static linux/amd64 build is published from the project root
(`hdtui-linux-amd64`, see the download page).

### Speed

Nothing but the remote servers is on the critical path:

| Step | Time |
|---|---|
| Second run: live domain + 14.5k-post catalog from disk | **~8 ms** |
| Warm search (score 14,535 posts + cached IMDb) | **~4 ms** |
| Cold run: domain probe (3 KB sitemap, first live batch wins) | ~150 ms |
| Cold run: full catalog, 15 sitemaps in parallel | ~170 ms |
| Resolve all qualities (movie page prefetched while you choose) | one hop per stage |

- The catalog, the live domain, IMDb canonicalisations and hblinks archive
  searches are cached on disk (`$HDTUI_CACHE_DIR`, else `$XDG_CACHE_HOME/hdtui`,
  else `~/.cache/hdtui`), so only the first run per several hours hits the site.
- Scoring uses pre-normalised catalog tokens and a length bound that rejects
  most non-matches before the similarity runs.
- Startup warms TLS to the site, hubdrive, hubcloud and gamerxyt; duplicate
  in-flight requests are shared (six qualities asking for one archive search
  send one request); the archive ranking is hedged against the direct chain.
- `HDTUI_TIMING=1` prints per-phase timings.

Some mirrors (the `10Gbps` / `PixelServer` buttons) end on an HTML
interstitial that carries the real file URL — usually a signed Google Drive
link — in its own address or body. The resolver walks through those instead of
declaring the mirror dead, which is what made pages whose only mirrors are
Google Drive-backed resolve to nothing. Google Drive ignores `Range`, so those
links download single-stream (aria2c's splitting would otherwise fail with
`Invalid range header`).

Every resolved mirror is **verified with a 1-byte ranged GET** before it is
offered: a dead mirror (404) or an HTML landing page is dropped instead of being
handed to aria2c, pixeldrain `/u/<id>` pages are converted to the real
`/api/file/<id>` download, and a quality whose mirrors are all dead falls back to
the archive. If a download still fails, the next mirror of the same quality is
tried, and the file is saved under the server's own name
(`Fighter.2024.1080p...mkv`, not `negn6f`).

Archive fallback matches the title as well as the quality — without that check
it once offered *Street Fighter (2026)* for *Fighter (2024)*.

Search uses the site's full sitemap catalog — the WordPress `?s=` search
currently redirects guests to the homepage, which is why lookups silently
matched unrelated "recent posts". IMDb canonicalisation always runs, so
"fighter" resolves to **Fighter (2024)** rather than Street Fighter, and a
typo like "figher" is interpreted ("The Fighter") before falling back to the
hblinks archive.

**Providers:** the search pool spans two sites — HDHub4u and TodayTVSeries
(TV series, unique method: every episode link is a base64-encoded direct
renewgap.com URL, no shortener). Matches are tagged `[hdhub]` / `[ttv]` and the
resolver dispatches on the provider. Optional FlareSolverr
(`HDTUI_FLARESOLVERR=http://host:8191`) unlocks the Cloudflare-protected sites
from the FMHY lists (psarips, best-moviez, free-movies, tuktukcinemas, mkvbase);
solved sessions are cached ~1 h and injected into downloads too.

The resolution logic also exists as Python (`hdhub_agent.py`, JSON CLI +
HTTP API for apps and agents); the Rust TUI no longer uses it.

Menus:

1. **Find a movie / show** — type a name or IMDb id → scored matches → quality menu (label, server, link count, best server) → per-link actions: download best (aria2c 16 connections per server, split across every mirror of the same file), download a specific link, copy URL / ready-made aria2c command to clipboard
2. **Resolve a movie page URL** — same quality/link menus for a pasted HDHub4u URL
3. **Resolve a server link** — paste a hubdrive / hubcloud / hubcdn link directly
4. **Netflix download** — paste a netflix.com/title URL, pick quality (best/2160/1440/1080/720), optional season/episode, runs `download-netflix.sh` (needs the project folder + yt-dlp)

Esc / Ctrl+C at any menu goes back one level; Esc at the main menu quits.

---

## HDHub Agent (name / IMDb id → direct links)

`hdhub_agent.py` is the machine-friendly layer on top of `hdhub4u_bypass.py`.
You give it a title ("jailer 2"), an IMDb id (`tt33318732`) or a full URL, and it:

1. resolves IMDb ids to titles (public IMDb suggestion API — no key needed)
2. probes the rotating HDHub4u domains and finds the live one automatically
3. searches the site, picks the best-matching movie page (scored; a year mismatch is penalised)
4. resolves every quality concurrently through the same timer-skip chain as the bypass script
5. falls back to the `hblinks.lol` archive when the site has no good match or nothing resolves
6. downloads with aria2c (16 connections) when asked

Everything speaks JSON, so an application or AI agent can drive it directly.

### CLI

```bash
cd /Users/thegt/netflix-downloader

# find the movie page for a name / imdb id
python3 hdhub_agent.py search "jailer 2"
python3 hdhub_agent.py search "jailer 2" --json

# resolve direct links (JSON output) — by name, IMDb id, or server link
python3 hdhub_agent.py resolve "jailer 2" -q 1080p
python3 hdhub_agent.py resolve tt33318732 -q 4K
python3 hdhub_agent.py resolve "https://hubdrive.blog/file/2286128661"

# resolve + download the best link for a quality
python3 hdhub_agent.py download "jailer 2" -q 720p
```

### HTTP API

```bash
python3 hdhub_agent.py serve --port 8377
```

| Endpoint | What it does |
|---|---|
| `GET /health` | liveness + the currently live domain |
| `GET /search?q=<name or imdb id>` | scored list of matching movie pages |
| `GET /resolve?q=...&quality=4K[&index=N]` | all qualities + direct links, `best` highlighted |
| `GET /download?q=...&quality=720p` | starts a background download task |
| `GET /status[?task=<id>]` | download task progress |
| `GET /openapi.json` | OpenAPI spec — point any agent/tooling at it |

Example:

```bash
curl "http://127.0.0.1:8377/resolve?q=tt33318732&quality=1080p"
```

Every resolve response carries `query`, `imdb`, `matches` (with scores), the
chosen `match`, and per-quality entries: `label`, `server`, `resolved_via`,
`size_bytes`, `links` and `best`. Direct links expire in 5–8 hours — re-resolve
on a 403.

---

## HDHub4u Downloader (timer & redirect bypass)

### What it does

On HDHub4u, every download button leads through a chain of timer pages:

```
movie page  ->  hubdrive.blog / hubcdn.club / greenmotors.club
            ->  hubcloud.mov/drive/<id>     ("Please Wait While Page is loading")
            ->  gamerxyt.com/hubcloud.php   ("Generate Direct Download Link")
            ->  direct file                 (Cloudflare R2 presigned / Pixeldrain / ...)
```

The **greenmotors** links add their own timer before the mirrors page:

```
greenmotors.club/?id=...  ->  greenmotors.cc/homelander/  (mediator)
                          ->  [CLICK TO CONTINUE] -> 5-second countdown
                          ->  hblinks.lol/archives/XXXXX   (the mirrors page)
```

The script skips that timer too: it never opens greenmotors at all. It searches
the public HUBLinks archive for the movie, picks the mirror page by quality and
verifies it by comparing the expected file size in the movie-page label
(e.g. `[1.3GB]`) with the real `File Size` shown on the HubCloud page.

The script skips all of that by calling the same endpoints directly:

1. Parses the movie page and lists every quality.
2. For **hubdrive** links it fetches the page, pulls the hidden `hubcloud.mov/drive` link, then the hidden `gamerxyt` link, then extracts the final direct links — no page timer is ever executed.
3. For **greenmotors/hubcdn** links (obfuscated JavaScript redirects) it uses the public HUBLinks archive (`hblinks.lol` WordPress API) to find the same movie/quality, then resolves its HubCloud links the same way.
4. Downloads with **aria2c, 16 connections** (≈100 MB/s on Cloudflare R2) with automatic resume, or falls back to `curl`.

### Install

```bash
# Python dependency (curl-cffi gives a real Chrome TLS fingerprint)
pip3 install requests curl-cffi --break-system-packages

# Fast multi-connection downloader (optional but strongly recommended)
brew install aria2
```

### Usage

```bash
cd /Users/thegt/netflix-downloader

# 1. See every quality + all direct links (no timer, no browser)
python3 hdhub4u_bypass.py -l "https://new17.hdhub4u.cl/jailer-2-2026-hindi-webrip-full-movie/"

# 2. Resolve only one quality
python3 hdhub4u_bypass.py -q 4K    "https://new17.hdhub4u.cl/..."
python3 hdhub4u_bypass.py -q 1080p "https://new17.hdhub4u.cl/..."
python3 hdhub4u_bypass.py -q 720p  "https://new17.hdhub4u.cl/..."

# 3. Resolve and download the 4K file
python3 hdhub4u_bypass.py -q 4K -d "https://new17.hdhub4u.cl/..."

# 4. Resolve a single server link (hubdrive / hubcloud / hubcdn)
python3 hdhub4u_bypass.py -b "https://hubdrive.blog/file/2286128661"

# 5. Interactive picker
python3 hdhub4u_bypass.py -i -d "https://new17.hdhub4u.cl/..."
```

### Shortcut wrapper

```bash
./bypass-hdhub4u.sh list         "https://new17.hdhub4u.cl/..."
./bypass-hdhub4u.sh 4k           "https://new17.hdhub4u.cl/..."
./bypass-hdhub4u.sh 1080p        "https://new17.hdhub4u.cl/..."
./bypass-hdhub4u.sh grab4k       "https://new17.hdhub4u.cl/..."   # resolve + download
./bypass-hdhub4u.sh link         "https://hubdrive.blog/file/2286128661"
./bypass-hdhub4u.sh interactive  "https://new17.hdhub4u.cl/..."
```

### Tampermonkey userscript

`hdhub4u-bypass.user.js` does the same thing inside the browser, with no terminal.

**Install**

1. Install the [Tampermonkey](https://www.tampermonkey.net/) extension in Chrome.
2. Open the Tampermonkey dashboard → **+** (new script).
3. Paste the whole contents of `hdhub4u-bypass.user.js` and save (Ctrl/Cmd + S).
   Alternatively, drag the file into a Chrome window; Tampermonkey offers to install it.
4. On the first run Tampermonkey may ask for cross-domain permissions — click **Always allow**.

**Use**

- Open any HDHub4u movie page. A **HDHub4u Direct Links** panel appears bottom-right.
- Every quality is resolved automatically. Each row shows its server and the direct links, with:
  - **Open** — starts the download in the browser
  - **Copy** — copies the direct URL
  - **aria2** — copies a ready-made 16-connection `aria2c` command
- **Re-resolve** refreshes expired links.
- The panel also works when opened directly on a `hubdrive.blog/file/...` or `hubcloud.*/drive/...` page, so the timer pages are never needed.

How it skips the timers:

| Original page | What the userscript does |
|---|---|
| hubdrive.blog (6 s timer) | reads the hidden HubCloud link from the page HTML |
| hubcloud (loading timer) | reads the hidden gamerxyt link from the page HTML |
| gamerxyt (Generate link) | parses the final R2/Pixeldrain links from the HTML |
| greenmotors mediator (5 s countdown) | never visits greenmotors — finds the mirror page on hblinks.lol and verifies it by file size |

Speed: every quality resolves concurrently (pool of 6), identical URLs are fetched once, the archive search starts the moment the page loads, and there are no artificial delays. A typical 9-quality movie page resolves in ~2–6 s wall clock (each row's time is shown), instead of 15–20 s of sequential timer pages.

### Server types it returns

| Server | What it is | Notes |
|---|---|---|
| **T3 Server** | `hubcloud.mov/drive/t3dl.php?id=...` | intermediate, one more redirect |
| **FSLv2 Server** | Cloudflare R2 presigned URL | direct file, 5 h expiry, fastest |
| **FSL Server** | Cloudflare R2 presigned URL | direct file, 8 h expiry |
| **PixelServer** | pixeldrain.dev | third-party host |
| **10Gbps Server** | pixel.hubcloud.mov | third-party host |
| **Buzz Server** | fuckingfast.net | third-party host |

The downloader automatically prefers **FSLv2 → FSL** (direct R2 links), because they resume and saturate a connection with aria2c.

### Notes

- Links expire (5–8 hours): re-run the script if a link returns 403.
- The 480p `hubcdn.club` option sometimes has no archive match; use 720p/1080p/4K instead.
- R2 presigned links sign the HTTP method, so `HEAD` requests fail — use a ranged `GET` (or just download).
- Output goes to `./downloads` (`-o` to change).
- `hblinks.lol` search is only used for the obfuscated greenmotors/hubcdn links; hubdrive links resolve directly.

---

## Netflix Downloader

A minimal-risk, high-throughput Netflix downloading setup using yt-dlp.

### Features
- **4K Quality**: Downloads up to 4K UHD (2160p), preferring Dolby Vision when available
- **Fast Throughput**: Multi-threaded downloads with optimal chunk sizes
- **Minimal Risk**: Cookie-based authentication (no account credential exposure)
- **Season downloads**: `--season` / `--episode` filters, with a download archive so re-runs skip what you already have
- **Browser cookies**: `--browser chrome` reads cookies straight from your browser — no cookie file needed

> **Note:** yt-dlp officially lists Netflix as an unsupported site (it is DRM-protected),
> so results depend on what your cookies/extractor chain can reach. Use
> `--list-formats` first to see what is actually available for your account.

### Quick Start

#### 1. Install Dependencies

```bash
# Install Homebrew (if not already installed)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Install yt-dlp and ffmpeg
brew install yt-dlp ffmpeg
```

#### 2. Authenticate

Either export cookies:

```bash
cd /Users/thegt/netflix-downloader
./extract-cookies.sh
```

(saves `netflix-cookies.txt`; the script validates it contains `NetflixId`/`SecureNetflixId`),
or just point the downloader at the browser you are logged in on:

```bash
./download-netflix.sh "https://www.netflix.com/title/81234567" --browser chrome
```

#### 3. Download a Title

```bash
# Download in best quality
./download-netflix.sh "https://www.netflix.com/title/81234567"

# Download with specific quality (4K)
./download-netflix.sh "https://www.netflix.com/title/81234567" --quality 2160

# Download entire season
./download-netflix.sh "https://www.netflix.com/title/81234567" --season 1

# Download one episode
./download-netflix.sh "https://www.netflix.com/title/81234567" --season 1 --episode 3

# See what formats are available first
./download-netflix.sh "https://www.netflix.com/title/81234567" --list-formats
```

Notes:
- Completed episodes are recorded in `downloads/.download-archive.txt`; re-running a season download only fetches what is missing.
- Paths in `config.env` (`COOKIE_FILE`, `DOWNLOAD_DIR`) are relative to the script folder, so the script works from any working directory.
- Failed runs print targeted fixes (expired cookies, wrong URL, resume).

---

## Configuration

### Netflix (config.env)
- Download directory
- Quality preferences
- Thread count for faster downloads
- Audio language preferences

### HDHub4u
- Output directory: `--output ./downloads`
- Quality filter: `--quality 4K|1080p|720p`

---

## Tips for Best Results

### Netflix
- **Login to Netflix in Chrome/Safari first** before extracting cookies
- **Use a stable internet connection** for 4K downloads (25+ Mbps recommended)
- **Check available qualities** with `--list-formats` flag
- **Downloads are saved** to `./downloads/` by default

### HDHub4u
- **Install curl-cffi** for a Chrome TLS fingerprint
- **Install aria2** for 16-connection downloads (≈100 MB/s on R2)
- **Start with the biggest file you want** — links expire in 5–8 hours
- **Interactive mode** helps when multiple options are available

---

## Troubleshooting

### Netflix: "No video found" error
- Refresh your Netflix cookies (they expire every 20-30 days)
- Run `./extract-cookies.sh` again

### Netflix: "DRM protected" error
- yt-dlp has no DRM removal — DRM-protected titles cannot be downloaded; yt-dlp lists Netflix as an unsupported site
- Check what your cookies can actually reach with `--list-formats`

### Netflix: Slow download speeds
- Increase thread count in `config.env`: `CONCURRENT_FRAGMENTS=16`
- Check your internet connection

### HDHub4u: "could not resolve (server uses an obfuscated redirect)"
- The 480p hubcdn link occasionally has no archive entry; pick another quality
- Make sure `pip3 install curl-cffi` succeeded

### HDHub4u: 403 on a direct link
- The presigned URL expired (5–8 h). Re-run the script to generate fresh links

### HDHub4u: slow download
- `brew install aria2` — the script auto-uses 16 connections when available

---

## Files Overview

```
netflix-downloader/
├── README.md                    # This file
├── config.env                   # Netflix configuration
├── setup.sh                     # Dependency installation
├── extract-cookies.sh          # Netflix cookie extraction
├── download-netflix.sh         # Netflix download script
├── hdtui/                      # Rust TUI: interactive menus (cargo run)
├── hdhub_agent.py              # HDHub Agent: name/IMDb -> links (CLI + JSON API)
├── hdhub4u_bypass.py           # HDHub4u timer/redirect bypass (core resolver)
├── bypass-hdhub4u.sh           # Shortcut wrapper
└── hdhub4u-bypass.user.js      # Tampermonkey userscript (browser version)
```

---

## Requirements

### Common
- macOS
- Homebrew

### Netflix Only
- yt-dlp
- ffmpeg
- Chrome or Safari (for cookie extraction)

### HDHub4u Only
- Python 3.8+
- requests or curl-cffi
- aria2 (optional, for 16× faster downloads)
