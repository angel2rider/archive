# mediares — one adapter per source, for sources you may fetch from

`mediares/` is a resolver where **every source is a module of its own**. There is
no shared scraping step and no shared idea of what a "quality" is, because no two
sources end on a file the same way. The framework only does the three things
that genuinely are common: discovery, believing a link, saving the bytes.

Shipped adapters:

| Adapter | How it ends on a file | Why it is its own code |
|---|---|---|
| `archive_org` | metadata API JSON → `/download/<id>/<file>` | one item is many files; some items are borrow-only, where no link exists at all |
| `jellyfin` | `/Items/<id>` JSON → `/Videos/<id>/stream?static=true` | reachable only with `JELLYFIN_URL` + API key; ids are 32-char hex inside a client-side route |
| `direct` | already a file URL | no site logic; only claims paths ending in a media extension, and still probes |

```bash
python3 -m mediares.cli sources
python3 -m mediares.cli search "night of the living dead"
python3 -m mediares.cli resolve https://archive.org/details/night_of_the_living_dead --verify
python3 -m mediares.cli download https://archive.org/details/night_of_the_living_dead --label 1080
```

## The contract

A module in `mediares/sources/` needs three things:

```python
NAME = "example"                 # becomes Link.source; used by --source
def matches(url) -> bool: ...
def resolve(url, timeout=20) -> ResolveResult: ...
```

And optionally:

```python
LABEL = "Human name for the listing"
def search(query, limit=10) -> list[Candidate]      # if the source can search
def availability() -> (bool, str)                    # if it needs configuration
```

`ResolveResult` holds `title`, `links` and `notes`. A note is where an adapter
explains something the caller cannot fix by retrying: "borrow-only item", "no
playable files among the 40 listed", "jellyfin not configured".

## The two rules that live in the framework

**A link is bytes, not a page.** `verify.probe` sends `Range: bytes=0-0` and
checks the answer: 200/206 with a non-HTML mime is a file; 200 with `text/html`
is an interstitial or a login wall and is never handed to the downloader. The
`Content-Range` header gives the total size; `Accept-Ranges` says whether the
download can be split and resumed.

**Resolve, then verify, then save.** `download.fetch` uses `aria2c` when it is
installed (16 connections, resume, one file name) and `curl -C -` when it is not.

## Adding a source

Write the module, then run `python3 -m mediares.cli sources` — it is discovered
automatically. Keep the parsing inside the adapter: a helper shared between two
adapters would have to assume two sites behave alike, and they do not.
