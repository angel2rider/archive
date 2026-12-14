# Prior art: who already resolves these hosts, and what they do differently

Research date: 2026-12-12. Method: GitHub code search (`gh api -X GET search/code`, ~25 queries),
repository search, then reading the actual source of every promising hit. All snippets below are
quoted verbatim from the repos named — nothing here is inferred or guessed. Where a repo was *not*
read, it is not listed.

Auth note: `gh auth status` was checked at start; **angel2rider** was active and stayed active.
All calls used `GH_TOKEN=$(gh auth token --user angel2rider)` regardless.

## Headline

1. **Our greenmotors → hubcloud → gamerxyt chain is independently confirmed by four separate
   implementations** in four languages (Python, Kotlin ×2, Rust), all agreeing on the exact
   decode order. Our chain is right.
2. **GDFlix (gdflix.vip / gdlink.dev) is already solved, and it does not need a Turnstile token.**
   The `action_token` POST parameter is sent **empty**. The site takes a *static* 40-hex key
   instead. This is the single biggest finding.
3. **FilePress is solved two ways**, and neither is the `downlaod` → `INDEX_CLONE_FAILED` shape we
   were fighting. One is a two-step `downlaod`/`downlaod2` pair requiring
   `method: "publicDownlaod"` (a field we were likely omitting); the other sidesteps the index
   clone entirely via a Telegram endpoint.
4. **downloadhub.tw `dh_open_link` and the 691544349.xyz aggregator have zero prior art.** Do not
   burn more search budget there — see "Negative results".
5. The real-world Cloudflare answers in this ecosystem are: `curl_cffi` with Chrome TLS
   impersonation (free, works on gdflix), and **paid** Peak.fo Turnstile solving (only for
   shrinkearn/clk.sh-family shorteners, *not* needed for gdflix).

## Table

`pushed` is the GitHub `pushed_at` — for several of these repos the pushes are bot-generated
builds, so treat it as "repo alive", not "code recently hand-written".

| repo | ⭐ | covers | technique in one line | verdict | last push |
|---|---|---|---|---|---|
| [MeherMankar/FZBypassBot](https://github.com/MeherMankar/FZBypassBot) `FZBypass/bypass/{ddl,dlinks,scrape}.py` | 9 | hdhub4u, 4khdhub, greenmotors, hubcloud, hubdrive, hubcdn, gdflix, filepress, extralink, hblinks | A 7k-line async Python library: one function per host, every one of our chains present in one place | **better than ours** — it is the reference implementation | 2026-10-08 |
| [Skywave22/TJ-Plugins](https://github.com/Skywave22/TJ-Plugins) `*/plugin.js` | 5 | **gdflix / gdlink.dev**, hubcloud, Movies4u | `POST /{file,mfile}/{fid}` with `action=…&key=<static>&action_token=` (empty token) | **solves a site we are blocked on** | 2026-12-02 |
| [xr3ed/xr3ed-Repo](https://github.com/xr3ed/xr3ed-Repo) `4KHDHub/**` | 4 | 4KHDHub, greenmotors, hubcloud, hubcdn, hblinks | Kotlin extractor set + the `s('o',…)` regex and a remote `domains.json` | equivalent (cleaner `a.btn` label parsing) | 2026-12-12 |
| [Latrixz/cloudstream-asian](https://github.com/Latrixz/cloudstream-asian) `sources/Uhdmovies`, `sources/_mod-common/ModFiles.kt` | 3 | **uhdmovies.ceo**, MoviesMod family, driveseed | Full hidden-form gate walker (`_lp_*` fields, script-set cookie, `lp_go`) | **solves a site we are blocked on** (UHDMovies) | 2026-12-12 |
| [SaurabhKaperwan/CSX](https://github.com/SaurabhKaperwan/CSX) | 153 | **vegamovies**, vcloud, hubcloud, 4k/uhd | Dynamic domain registry at `Utils/urls.json` + `VCloud` double-`atob` | **solves a site we are blocked on** (VegaMovies domain) | 2026-10-02 |
| [mesamirh/MovieBox-Tui](https://github.com/mesamirh/MovieBox-Tui) `src/providers/fourkhdhub/hubcloud.rs` | 3003 | 4KHDHub, greenmotors, hubdrive, hubcloud, pixeldrain | Rust port; strict URL validation (`/drive/`, `/file/`) + scoring | equivalent, very strict | 2026-12-09 |
| [CraftyPythonDeveloper/stream-index](https://github.com/CraftyPythonDeveloper/stream-index) | 0 | hdhub4u | Stremio addon, plain `httpx`; same two-regex blob union, plus a `blog_url?re=` fallback we may not have | equivalent (fallback worth stealing) | 2026-08-08 |
| [anasty17/mirror-leech-telegram-bot](https://github.com/anasty17/mirror-leech-telegram-bot) | — | **filepress** | `downlaod` → `downlaod2` with `method: "publicDownlaod"` | **better than ours** for FilePress | active |
| [iceblinker/sootio](https://github.com/iceblinker/sootio) `lib/http-streams/resolvers/http-resolver.js` | 2 | gdlink.dev, hubcloud, FlareSolverr | FlareSolverr/CF-cookie cache; **skips** CF path for hubcloud | informational | 2026-02-09 |
| [Gujal00/ResolveURL](https://github.com/Gujal00/ResolveURL) | 241 | — | **Does not contain any of our hosts.** 245 plugins, zero hubcloud/gdflix/filepress | negative result | 2026-12-11 |

---

## Chain 1 — greenmotors → hubcloud → gamerxyt (our solved chain): confirmed 4×

Four independent implementations decode the greenmotors `?id=` token the same way. **The order is
base64 → base64 → ROT13 → base64 → JSON → base64 of `["o"]`.** Note the token is *not* on the
`?id=` page's normal DOM — it is inside a JS call `s('o','…')`.

**FZBypassBot** (`FZBypass/bypass/ddl.py`, `greenmotors()`, pure HTTP):

```python
    def _decode_token(token: str) -> str:
        """Apply the full transformation chain to extract the final URL."""
        s = _b64d(token)          # step 1: base64 decode
        s = _b64d(s)              # step 2: base64 decode
        s = _codecs.encode(s, "rot_13")  # step 3: ROT13
        s = _b64d(s)              # step 4: base64 decode
        data = _json.loads(s)     # step 5: JSON parse → {w, l, o}
        encoded_url = data.get("o", "")
        ...
        return _b64d(encoded_url)  # step 6: base64 decode the final URL
...
        # Extract token from: s('o', 'TOKEN', ...)
        token_m = _re.search(r"s\('o','([^']+)'", r.text)
```

**xr3ed 4KHDHub** (`Utils.kt`) matches *two* spellings and concatenates all matches — this is more
robust than a single match, because some WP pages emit several blobs:

```kotlin
private val REDIRECT_REGEX =
    Regex("s\\('o','([A-Za-z0-9+/=]+)'|ck\\('_wp_http_\\d+','([^']+)'")

suspend fun getRedirectLinks(url: String): String {
    ...
    val combined = StringBuilder(128)
    for (m in REDIRECT_REGEX.findAll(html)) {
        m.groups[1]?.value?.let(combined::append)
            ?: m.groups[2]?.value?.let(combined::append)
    }
    ...
        val decoded = base64Decode(
            pen(base64Decode(base64Decode(combined.toString())))   // pen() == ROT13
        )
        val json = JSONObject(decoded)
        val encodedUrl = base64Decode(json.optString("o"))
```

**MovieBox-Tui** (Rust, `src/providers/fourkhdhub/hubcloud.rs`) — same six steps, and it accepts a
second redirector domain we were not tracking:

```rust
fn validate_greenmotors_url(raw: &str) -> Result<(), FourKHdHubError> {
    ...
        || (!host.contains("greenmotors.") && !host.contains("greenmountmotors."))
```

**What it implies for us:** nothing to change in the decode. Two things to adopt:

- Union *all* `s('o',…)` **and** `ck('_wp_http_\d+',…)` matches rather than the first one; some
  posts carry the payload in the `ck(...)` (WP HTTP API) form instead.
- Add `greenmountmotors.*` as an accepted host alias.
- **Stremio `stream-index` has a fallback we do not appear to have:** if JSON `o` is empty, it GETs
  `blog_url?re=<b64(data)>` and reads the body text. That handles posts where `o` is blank.

## Chain 2 — hubcloud → gamerxyt: confirmed, plus the live-domain problem solved

`FZBypass/bypass/dlinks.py`, `hubcloud()` — the whole two-step, including the **host-rewrite
trick** we should copy (any `*hubcloud*` host is rewritten to one canonical live host before use):

```python
    request_url = (
        parsed_url._replace(netloc="hubcloud.ist").geturl()
        if "hubcloud" in source_host.split(".")
        and source_host != "hubcloud.ist"
        else url
    )
...
    m = _re.search(
        r"""(?:var\s+url|["']url["'])\s*[:=]\s*["'](https?://[^'"]+/hubcloud\.php[^'"]*)["']""",
        r1.text, _re.IGNORECASE)
    if m:
        ajax_url = m.group(1)
    else:                                    # fallback to the #download anchor
        ajax_url = soup1.find("a", id="download")["href"]
...
    r2 = await http.get(ajax_url, headers={"User-Agent": ua, "Referer": "https://hubcloud.ist/"})
```

It also detects the **expired-token page by `#size == "NAN"`**, which is a cheap retry signal:

```python
    size_el = soup2.find(id="size")
    if size_el and size_el.text.strip() in ("NAN", "NAN "):
        raise DDLException("HubCloud: token expired — retry")
```

The Kotlin set (`xr3ed`, `Extractor.kt`) parses the *result* page by CSS rather than by host
whitelist, on `.btn` anchors — cleaner than our host matching:

```kotlin
        val href = if ("hubcloud.php" in realUrl) realUrl else
            app.get(realUrl).document.selectFirst("#download")?.attr("href").orEmpty()
        ...
        val size = document.selectFirst("i#size")?.text().orEmpty()
        val header = document.selectFirst("div.card-header")?.text().orEmpty()
        document.select("a.btn").amap { element ->
            val link = element.attr("href"); val label = element.ownText().lowercase()
```

**Live-domain registry (high value, low effort).** Two repos publish machine-readable domain lists
that are actually maintained — this is how the ecosystem survives domain churn instead of
hard-coding:

```jsonc
// https://raw.githubusercontent.com/SaurabhKaperwan/Utils/refs/heads/main/urls.json  (read 2026-12-12)
{ "4khdhub": "https://4khdhub.one",
  "hdhub4u": "https://new18.hdhub4u.cl",
  "hubcloud": "https://hubcloud.mov",
  "gdflix":  "https://new11.gdflix.io",
  "uhdmovies": "https://uhdmovies.ceo",
  "vegamovies": "https://1vegamovies.shop",
  "multimovies": "https://m1.multimovies.bar",
  "moviesmod": "https://moviesmod.free", ... }
```

xr3ed uses a second one, `https://raw.githubusercontent.com/sad25kag/TVVVV/refs/heads/main/domains.json`
(**returned 404 on 2026-12-12 — that one is dead**, listed so nobody re-tries it).

`sootio` additionally ships a hard **dead-domain list** — cheap protection against burning retries:

```js
const DEAD_HUBCLOUD_DOMAINS = new Set([
    'hubcloud.ink', 'hubcloud.co', 'hubcloud.cc', 'hubcloud.me', 'hubcloud.xyz'
]);
```

And it explicitly records that hubcloud does *not* need the Cloudflare detour — i.e. if we are
proxying hubcloud through a browser/FlareSolverr, that is wasted work:

```js
function shouldBypassFlareSolverr(domain) {
    const lower = domain.toLowerCase();
    return lower.includes('hubcloud') || lower.includes('hubdrive') || lower.includes('hubcdn');
}
```

## Chain 3 — hubcdn.wiki: solved outright (4 lines)

`FZBypass/bypass/ddl.py`, `hubcdn()`. The redirect page carries `var reurl = …?r=<b64>`; the base64
payload is itself a query string whose `link=` value is the real URL:

```python
    match_reurl = _re.search(r'var\s+reurl\s*=\s*["\']([^"\']+)', response.text)
    encoded = parse_qs(urlparse(match_reurl.group(1)).query).get("r", [""])[0]
    decoded = base64.b64decode(encoded).decode("utf-8")
    destination = parse_qs(urlparse(decoded).query).get("link", [""])[0]
```

Kotlin equivalent (`Extractor.kt`, `Hubcdnn`): `Regex("r=([A-Za-z0-9+/=]+)")` then
`base64Decode(encoded).substringAfterLast("link=")`.

## Chain 4 — hblinks.lol: solved, and the selector matters

`FZBypass/bypass/scrape.py`, `hblinks()` — the container fallback ladder is the reusable part:

```python
    content = (
        soup.select_one("article")
        or soup.select_one("div.entry-content")
        or soup.select_one("main")
        or soup
    )
    _SKIP_DOMAINS = ("hblinks.lol", "facebook.com", "twitter.com", "t.me",
                     "instagram.com", "whatsapp.com", "google.com")
```

But the Kotlin `Hblinks` extractor in `xr3ed` uses a **more precise selector** that skips
navigation/related-post links entirely — it goes straight for the link lists inside headings:

```kotlin
        val elements = runCatching {
            app.get(url).document
                .select("h3 a, h5 a, div.entry-content p a")
        }...
        when {
            "hubdrive" in lower -> Hubdrive().getUrl(href, name, subtitleCallback, callback)
            "hubcloud" in lower -> HubCloud().getUrl(href, name, subtitleCallback, callback)
            "hubcdn"   in lower -> HUBCDN().getUrl(href, name, subtitleCallback, callback)
```

**Implication:** use `h3 a, h5 a, div.entry-content p a` rather than "all external links in
`<article>`". The latter pulls in ad/related links that then have to be filtered; the former is
what the archive actually structures its entries with.

---

## BLOCKED → SOLVED: GDFlix / gdlink.dev (`action_token` Turnstile)

**This is the finding to act on first.** The Turnstile we have been treating as a wall is not one.
`Skywave22/TJ-Plugins` calls GDFlix's `generate()` with **`action_token=` empty** and a **static
40-hex key**. Read verbatim from `Movies4u/plugin.js` (same block appears in `KDMaza`, `PikaHD`,
`KatDrama`, `SSRMovies`):

```js
    var GDFLIX_HOST = 'new5.gdflix.io';   // gdflix.dev always redirects to the live newN host (fallback below)
...
    function post(action, pathBase) {
        return withTimeout(http_post('https://' + GDFLIX_HOST + '/' + pathBase + '/' + fid, {
            'User-Agent': UA,
            'Referer': pageUrlRef,
            'x-token': GDFLIX_HOST,
            'Content-Type': 'application/x-www-form-urlencoded'
        }, 'action=' + action + '&key=' + GD_KEY + '&action_token='), 15000).then(function (r) {
            try { return JSON.parse((r && r.body) || '{}'); } catch (_) { return {}; }
        });
    }
    var res = await Promise.all([
        post('instant', 'mfile').catch(function () { return {}; }),
        post('direct', 'file').catch(function () { return {}; })
    ]);
```

The key, and the *derivation* if the static one rotates (`KDMaza/plugin.js`):

```js
    //     action=direct & key=<static> & action_token=
    const GD_KEY = "acbe2066696a1d44345698deb3d9ebf9ae9bbdfd";
...
        const key = (html.match(/["']key["']\s*,\s*["']([0-9a-f]{20,})["']/) || [])[1] || GD_KEY;
        ... "action=" + action + "&key=" + key + "&action_token="), 15000);
```

So the full shape is:

| | |
|---|---|
| instant | `POST https://{host}/mfile/{fid}` body `action=instant&key={KEY}&action_token=` |
| direct | `POST https://{host}/file/{fid}` body `action=direct&key={KEY}&action_token=` |
| headers | `Referer: https://{host}/file/{fid}`, `x-token: {host}`, `Content-Type: application/x-www-form-urlencoded` |
| returns | JSON `{url: "…"}`; `instant` → `busycdn.xyz`, `direct` → `drive.google.com/open?id=…` |
| fid | last path segment of `/file/<fid>` |

Three more details worth taking:

- **`gdlink.dev` is only a redirector.** From the same file: *"gd.kmhd.me / gdlink.dev / gd.kmhd.eu
  are only redirectors: go to the live host directly, then through gdflix.dev (which always points
  at the current newN host) if that fails."* Its page loop is `[pageUrlRef, 'https://gdflix.dev/file/' + fid]`.
  So gdlink.dev does not need its own scraper at all — rewrite it to `gdflix.dev/file/{fid}`.
- **Sometimes you don't need the API.** Before POSTing, it greps the file page HTML for
  `/https:\/\/pub-[^\s"']+\.r2\.dev\/[^\s"']+\?token=[^\s"']+/g` and `busycdn\.xyz` — if either is
  already inline, done. Same `pub-*.r2.dev?token=` shape as our R2 URLs.
- **The Google `direct` result needs one more unwrap** — `drive.google.com/open?id=` is a page, and
  they convert it to a ranged URL by POSTing the `drive.usercontent.google.com/download` confirm
  form (`action=` + all `name`/`value` inputs).

`FZBypass`'s `gdflix()` is the *other* viable route and confirms the Cloudflare story honestly:

```python
    """
    GDFlix bypass — uses curl_cffi Chrome impersonation to bypass Cloudflare.
    curl_cffi is retained here because Cloudflare's TLS/JA3 fingerprint check
    rejects both httpx and cfscrape on this domain.
    """
        r = c.get(url, impersonate="chrome110", timeout=30)
        if "Just a moment" in html_text:
            raise DDLException("GDFlix: Cloudflare challenge not bypassed")
```

It also confirms `/pack/` pages exist and must be fanned out in **batches of 3 with 1.5 s sleeps**
or you get 429 — and that pack pages link child files as `a[href^='/file/']`.

**Honest caveat:** neither repo proves `new5.gdflix.io` / `new11.gdflix.io` are alive today; I read
code, I did not execute it. `acbe2066…` is a *static* key hard-coded in five plugins, so expect it
to rotate — prefer the `["']key["']\s*,\s*["'][0-9a-f]{20,}["']` extraction from the page first,
static key as fallback. And the empty `action_token` is the part most likely to change; if it starts
returning `{error: …}`, that is where to look.

## BLOCKED → SOLVED: FilePress (`/api/file/downlaod/`, INDEX_CLONE_FAILED)

Two working shapes. **Neither matches what we were sending.**

**(a) The two-step `downlaod` → `downlaod2` with `method: "publicDownlaod"`** — from
`anasty17/mirror-leech-telegram-bot`, `bot/helper/mirror_leech_utils/download_utils/direct_link_generator.py`:

```python
def filepress(url):
    try:
        url = get(f"https://filebee.xyz/file/{url.split('/')[-1]}").url
        raw = urlparse(url)
        json_data = {
            "id": raw.path.split("/")[-1],
            "method": "publicDownlaod",
        }
        api = f"{raw.scheme}://{raw.hostname}/api/file/downlaod/"
        res2 = post(api, headers={"Referer": f"{raw.scheme}://{raw.hostname}"}, json=json_data).json()
        json_data2 = { "id": res2["data"], "method": "publicDownlaod" }
        api2 = f"{raw.scheme}://{raw.hostname}/api/file/downlaod2/"
        res = post(api2, headers={"Referer": f"{raw.scheme}://{raw.hostname}"}, json=json_data2).json()
    except Exception as e:
        raise DirectDownloadLinkException(f"ERROR: {e.__class__.__name__}") from e
    if "data" not in res:
        raise DirectDownloadLinkException(f'ERROR: {res["statusText"]}')
    return f'https://drive.google.com/uc?id={res["data"]}&export=download'
```

Three things we were probably missing: the `"method": "publicDownlaod"` field (the typo is the
*server's*, it is required), the **second** call to `downlaod2` using the first call's `data`, and
the `filebee.xyz/file/<id>` normalization to canonicalize the host before hitting the API.
`INDEX_CLONE_FAILED` smells exactly like the two-step being collapsed into one.

**(b) Sidestep the index clone entirely — go to Telegram.** `FZBypass/bypass/dlinks.py`, `filepress()`:

```python
        resp = await http.post(
            f"{base}/api/file/telegram/downlaod/",
            json={"id": file_id},
            headers={"Referer": base, "Content-Type": "application/json"},
            timeout=_LONG_TIMEOUT)
        tg_id = _json.loads(resp.content)
    tg_url = tg_id.get("data", "") if tg_id.get("data") else ""
...
        token = tg_url.split("start=")[-1] if "start=" in tg_url else ""
        if token:
            idx_resp = await http.get(base, headers={"Referer": base}, timeout=_SHORT_TIMEOUT)
            js_m = _re.search(r'src="(/assets/index-[^"]+\.js)"', idx_resp.text)
            if js_m:
                js_resp = await http.get(f"{base}{js_m.group(1)}", ...)
                bot_m = _re.search(r"filepress_[a-zA-Z0-9]+_bot", js_resp.text)
                if bot_m:
                    tg_link = f"https://t.me/{bot_m.group()}/?start={token}"
```

`/api/file/telegram/downlaod/` takes `{"id": …}` only — **no `method` field, no two-step** — and
returns a `t.me/…?start=<token>` deep link. The bot's @username is not in the HTML; it is scraped
out of the hashed JS bundle at `/assets/index-*.js` via `filepress_[a-zA-Z0-9]+_bot`.

**Implication:** try (b) first — one POST, no index clone, and it produces a link a Telegram client
resolves. Use (a) only when we actually want the Google Drive `uc?id=` file.

## BLOCKED → SOLVED: UHDMovies (and the whole MoviesMod family gate)

`Latrixz/cloudstream-asian`, `sources/_mod-common/com/csasian/mod/ModFiles.kt`. This is the most
valuable *new* mechanism in the whole sweep — a generic walker for the `?sid=` / `_lp_*` hidden-form
gate chain that UHDMovies, MoviesMod and MoviesLeech all use:

```kotlin
    private val FORM   = Regex("""<form[^>]*method="POST"[^>]*action="([^"]+)"[^>]*>(.*?)</form>""", setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL))
    private val HIDDEN = Regex("""<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"""")
    private val SET_COOKIE = Regex("""(?:sc|s_343)\(\s*["']([\w-]+)["']\s*,\s*["']([^"']+)["']""")
    private val GO   = Regex("""[?&](lp_go|go)=([\w-]+)""")
    private val REPLACE = Regex("""location\.replace\(\s*["']([^"']+)["']""")

    suspend fun passGate(gateUrl: String): String? {
        var (pageUrl, html) = fetch(gateUrl, cookies)
        while (!GO.containsMatchIn(html) && hops < 6) {
            val form = FORM.findAll(html).firstOrNull { f -> HIDDEN.findAll(f.groupValues[2]).any { it.groupValues[1].startsWith("_") } } ?: return null
            val fields = HIDDEN.findAll(form.groupValues[2]).associate { it.groupValues[1] to unescape(it.groupValues[2]) }
            val next = fetch(form.groupValues[1], cookies, fields, pageUrl)   // POST, manual redirects
            hops++
        }
        val go = GO.find(html) ?: return null
        SET_COOKIE.find(html)?.let { cookies[it.groupValues[1]] = it.groupValues[2].replace("\\/", "/") }
        val (answerUrl, answer) = fetch("$origin/?${go.groupValues[1]}=${go.groupValues[2]}", cookies, referer = pageUrl)
        val target = REPLACE.find(answer)?.groupValues?.get(1)?.replace("\\/", "/")
```

Two non-obvious requirements that make this work, both stated in the source:

- **The gate client must have no cookie jar and no auto-redirect** — *"OkHttp's jar replaces a
  Cookie header we write, and the gate's key cookie is set in script, so the jar never has it"*.
  Cookies are set by JS (`sc("lp-…","…",60)`) and must be carried **by hand** across manual redirect
  hops. A normal `httpx`/`requests` session will silently break this.
- **The file must be picked by filename, not by link order** — description links appear before
  real ones. `files()` walks text nodes, remembers the last line containing a size (`[ 9.5 GB ]`) as
  the filename, and only accepts an `<a>` whose `href` matches `[?&]sid=` *and* that follows a name.

Then `hostStreams()` on the landed driveseed page:

```kotlin
                label.contains("Cloud Download", true) && href.startsWith("http") -> out += Stream("Cloud", href)
                label.contains("Instant Download", true) && href.startsWith("http") -> instant += …
        // Instant links redirect to video-seed.dev/?url=<the Google video URL>.
            val direct = Regex("""[?&]url=([^&]+)""").find(landed)?.groupValues?.get(1)?.let { URLDecoder.decode(it, "UTF-8") }
                ?: landed.takeIf { it.contains("googleusercontent") }
```

`Cloud Download` is already a direct `pub-….r2.dev/…` R2 file; `Instant Download` needs one hop
through `video-seed.dev/?url=<google video URL>` and then the `url=` param is the playback URL.
`/list/{id}` pages (whole seasons) are enumerated with `a[href*=/file/]` — this is also how you get
per-episode links for series.

## BLOCKED → domain solved: VegaMovies

No resolver needed — VegaMovies is on the same vcloud/hubcloud stack we already do (CSX's
`VegaMovies/Extractors.kt` literally reuses `VCloud`). What we were missing is only the **live
domain**: `1vegamovies.shop` (from `urls.json`, 2026-12-12). The `VCloud` extractor is worth copying
for its two decoders:

```kotlin
    fun extractDoubleAtob(html: String): String? {
        val regex = Regex("""var\s+url\s*=\s*atob\s*\(\s*atob\s*\(\s*['"]([^'"]+)['"]\s*\)\s*\)""")
        return regex.find(html)?.groupValues?.get(1)?.let { base64Decode(base64Decode(it)) }
    }
        Regex("var url = '([^']*)'").find(scriptTag) ?. groupValues ?. get(1) ?: ""
```

plus `document.select("h2 a.btn")` for the button list and the `BuzzServer` special case
(`GET $link/download` with `allowRedirects=false`, read the **`hx-redirect` header**).

---

## Negative results (searched, nothing exists)

Reported so nobody re-spends the budget. Each of these was checked via GitHub code search across
all of GitHub (match counts are the API's own `total_count`).

| target | queries run | result |
|---|---|---|
| `downloadhub.tw` / `d3.downloadhub.tw`, `wp-admin/admin-ajax.php` `action=dh_open_link`, `safelink_process.php` | `dh_open_link` (6 hits, **all** unrelated `devhelp`/D-Bus symbols), `"downloadhub" safelink` (105 hits, all uBlock/adguard **blocklists**) | **no prior art at all.** Nobody has published a `dh_open_link` resolver. It is ours to write. |
| `extralink.ink` | found in `FZBypass` (`extralink()`) — see below | partially solved, generic |
| `filepress.baby` specifically | `"filepress" downlaod` (384 hits) — every hit targets the generic `/api/file/…` API, none names `.baby` | host-agnostic code exists; the `.baby` TLD is just another instance |
| `691544349.xyz` (aggregator) | `691544349` (272 hits, all numerical datasets/CSV/NetCDF false positives) | **no prior art.** Nothing public has touched this host. |
| `katmoviehd.top` | `KatMovieHD language:kotlin` (23 hits) — the live providers are **streaming** (m3u8), not DDL | not a download resolver; current domain in one is `katmoviehd.tf` |
| `multishows.top` | `multishows language:kotlin` (1 hit, an unrelated unit test) | nothing |
| `filmgo.live`, `naijavault.com`, `stagatv.com`, `showbox.media` | `4KHDHub language:kotlin` and repo searches surfaced no provider for any of these | nothing |
| **yt-dlp** | grepped `yt_dlp/extractor/_extractors.py` (2478 lines) for hubcloud/filepress/gdflix/hubdrive | **0 matches.** yt-dlp will never handle these; no open PR seen. |
| **Kodi ResolveURL** | cloned `Gujal00/ResolveURL` (241⭐, 245 plugins) and grepped hubcloud/gdflix/filepress/gamerxyt | **0 matches.** The task brief's premise that ResolveURL has `HubCloud`/`GDFlix`/`FilePress` resolvers is **wrong for this fork**. Its `hubu.py` is `hubu.cloud`, unrelated. |
| **pip / npm** | `pypi.org/pypi/hubcloud/json`, `registry.npmjs.org/hubcloud` | both **404**. No published package. |

`extralink.ink` (part of the downloadhub chain) *does* have a resolver in
`FZBypass/bypass/ddl.py` — worth having even though downloadhub itself does not:

```python
            page = session.get(url, timeout=30, allow_redirects=True)
            server_id = parse_qs(parsed.query).get("id", [None])[0]
            ...
            time.sleep(5)                       # the /wk endpoint 404s without this delay
            response = session.get(f"{base}/wk/{server_id}", timeout=30,
                                   allow_redirects=False, headers={"Referer": str(page.url)})
            location = response.headers.get("Location")
            if location.rstrip("/").endswith("/404"):
                raise DDLException("ExtraLink: file is unavailable")
```

Needs a **mobile UA**, a real cookie session, and a ~5 s wait before `/wk/{id}`, which returns a
bare `302`. Cheap to add.

## On Turnstile and Cloudflare — the honest picture

Nothing in this ecosystem solves Turnstile for free. Two distinct mechanisms exist and they are
easy to confuse:

1. **`curl_cffi` TLS impersonation** — free, and it is what gets past the Cloudflare *bot check* on
   gdflix/uhdmovies-class hosts. `c.get(url, impersonate="chrome110")`. Not a captcha solver.
2. **Paid Turnstile solving** — `FZBypass/core/networking/turnstile_adapter.py` wraps
   `cloudscraper_turnstile`, which calls **peak.fo** with `PEAK_API_KEY`:

```python
  cloudscraper-turnstile is a drop-in replacement for cloudscraper that
  intercepts Turnstile / 5-second "Just a moment" challenges and solves
  them via the Peak.fo API (https://peak.fo).  It is synchronous ...
  A separate semaphore (_TS_SEMAPHORE, default 3) caps concurrent solves
  because each solve is a paid API call
```

   Crucial scoping: the module docstring says it is used **"exclusively for Cloudflare
   Turnstile-protected shorteners such as srnky.com, clksz.com, oii.la (shrinkearn.com / clk.sh
   ecosystem)"** — i.e. **not** for gdflix. That is consistent with finding (1): gdflix's
   `action_token` does not need a real token.
3. A third, free-ish route exists in `sootio`: **FlareSolverr** with a per-domain session cache and a
   CF-cookie cache (`FLARESOLVERR_URL`, `_FLARE_SESSION_TTL = 10 * 60 * 1000`, `cfCookieCache`).
   Self-hosted, no API key. The CF-detection predicate is a good copy-paste list of markers:
   `cf-mitigated`, `just a moment`, `cf_chl`, `challenge-platform`, `cf-turnstile`,
   `verify_turnstile`, `security check`. Its comment notes `cf_clearance` was **removed** as a marker
   because it false-positives on pages that merely mention the cookie name.

`sootio`'s `TurnstileInterceptor.kt` counterpart in `xr3ed` (`AnimeSailProvider/…`) is a **WebView**
approach: intercept the OkHttp request, check a target cookie (`_as_turnstile`), and if absent drive
a headless `WebView` on the UI thread to let the real challenge run, then replay the request with the
collected cookie. Free and robust, but requires a GUI/WebView — not usable from our CLI runner
without a browser, which we already have via the CF chrome profile.

## What to steal, ranked by impact

1. **GDFlix `action_token=` empty + `key=acbe2066…`** (`TJ-Plugins`). Converts a "blocked" site into a
   two-POST resolver. Highest value in this report. Prefer extracting `key` from page HTML
   (`["']key["']\s*,\s*["'][0-9a-f]{20,}["']`) over the static literal.
   `POST /mfile/{fid}` `action=instant`, `POST /file/{fid}` `action=direct`, headers
   `Referer`/`x-token`.
2. **FilePress via `/api/file/telegram/downlaod/`** (`FZBypass`) — one POST, no two-step, no index
   clone. Fall back to the `downlaod`→`downlaod2` pair **with `"method": "publicDownlaod"`** when we
   need a Google Drive file. Both are strictly better than what we have.
3. **The `passGate` hidden-form walker** (`ModFiles.kt`) — the generic answer to the whole
   MoviesMod/UHDMovies `?sid=` family, and structurally the same shape as downloadhub's
   `safelink_process.php` chain. The two invariants (no cookie jar + manual redirects; script-set
   cookies carried by hand) are the parts that are not obvious and would have cost us a day.
4. **`urls.json` live-domain registry** — 25 sites with current live domains, maintained:
   `https://raw.githubusercontent.com/SaurabhKaperwan/Utils/refs/heads/main/urls.json`. Replaces our
   per-site domain constants and stops the "dead domain" class of failure. Pair it with
   `sootio`'s `DEAD_HUBCLOUD_DOMAINS` denylist.
5. **Union both redirect-blob regexes and add the `blog_url?re=` fallback** (`xr3ed` + `stream-index`).
   Small change to code we already have; fixes posts where `o` is empty and adds the
   `ck('_wp_http_N',…)` spelling. Also accept `greenmountmotors.*`.
6. **`h3 a, h5 a, div.entry-content p a`** as the hblinks selector, and
   `h2 a.btn` / `a.btn` + `i#size` + `div.card-header` for hubcloud result pages — label-driven
   parsing instead of host whitelists, which is how upstream survives host churn.
7. **`NAN` size check** as an expired-token retry trigger; **`hx-redirect` header** for BuzzServer;
   **batch-3 + 1.5 s** pacing for gdflix `/pack/`; **5 s sleep** before extralink `/wk/{id}`.

## Still truly open (nobody has done it)

- `downloadhub.tw` `dh_open_link` → `safelink_process.php`. **No public code exists.** The `passGate`
  walker (#3) is the right template, and `extralink.ink` (#4's neighbour) is already solved, so the
  remaining gap is only the `admin-ajax.php` action call.
- `691544349.xyz`. Nothing at all is published. Likely needs a real browser for the interstitial,
  which we already have (`cf_chrome_profile`).

Repo health, for the record: `FZBypassBot` (9⭐) and `TJ-Plugins` (5⭐) are small but current —
`TJ-Plugins` was pushed **2026-12-02**, ten days ago. `CSX` (153⭐) is the most-starred of the
Indian-site set. `Cloudstream-extensions-phisher` (572⭐) is **not** a source repo any more: its
`master` branch contains only `README.md` and `docs/`, and the `builds` branch holds compiled
artifacts — do not clone it expecting Kotlin, you will get 13 KB of markdown.
`hexated/cloudstream-extensions-hexated` (398⭐) has not been pushed since **2024-08-17** and its
providers are stale.



