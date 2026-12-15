# video-encodes — download test harness

CI playground for pulling a movie from `a.111477.xyz` on a GitHub runner and proving the
bytes on disk are the **real, complete, playable film** — then deleting it.

```
a.111477.xyz/movies/<Title (Year)>/        plain autoindex, 21.7k titles
        |
        +-- file link  --307-->  p.111477.xyz/bulk?u=<file>   Cloudflare managed challenge
                                        |
                                        +-- Range-capable stream, 206, Matroska
```

## Tools

| file | role |
|---|---|
| `movies/a111477.py` | list a movie folder, resolve download URLs, byte-probe a link |
| `movies/cfclear.py` | pass the proxy's Cloudflare challenge once in real Chrome (CDP), cache `cf_clearance` |
| `movies/massdl.py` | SQLite queue: filter releases, download with segmented Range resume, 429/403 handling |
| `movies/scripts/verify_movie.py` | ffprobe + decode-sampling + sha256 proof that a file is a valid feature film |
| `movies/scripts/ci_summary.py` | renders the verify report into the job summary |

## Workflow

`.github/workflows/download-test.yml` (`workflow_dispatch`):

1. environment report (cores, disk, chrome)
2. solve the Cloudflare challenge with real Chrome under `xvfb-run`
3. queue one release for the given page + filter (`--pick smallest|best`, size cap)
4. download it with the segmented engine (auto re-solves the cookie if it expires)
5. verify: size == listing, Matroska container, video stream, runtime >= min minutes,
   decodes 45 s at intro/middle/ending, sha256
6. upload the JSON report, **delete the movie**, print free space

Run it:

```bash
gh workflow run download-test -f page="https://a.111477.xyz/movies/<Title>-%20%282025%29/" \
  -f match=1080p -f pick=smallest -f max_gb=9
gh run watch
```

Default inputs target a ≤9 GB 1080p release, which fits comfortably on a runner's disk.

## Local use

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python movies/a111477.py list "<page>"           # what's available
.venv/bin/python movies/massdl.py add --movie "<page>" --pick best
.venv/bin/python movies/massdl.py run --parallel 2 --conns 12
python3 movies/scripts/verify_movie.py downloads/*/*.mkv
```

The challenge solver needs Chrome (macOS/Linux); on a headless box run it under `xvfb-run`.

## HDHub4u download test

`.github/workflows/hdhub-download-test.yml` (`workflow_dispatch`) proves the
HDHub4u chain end-to-end on real runners, one matrix job per movie
(`movies/scripts/ci_hdhub_download.py`):

1. title search -> live domain (`domains.json` first) -> movie page
2. every quality resolved; each link probed with a 1-byte Range GET and the
   first real file chosen (dead mirrors and HTML interstitials are skipped)
3. aria2c at max settings: 16 connections/server, 32 splits, every mirror of
   the file; single stream when the host ignores Range
4. `verify_movie.py`: downloaded size == the server's Content-Range total,
   Matroska, runtime, decode samples at intro/middle/ending, sha256
5. JSON report + log uploaded as artifacts, file deleted

```bash
gh workflow run hdhub-download-test \
  -f movies="Prey 2022,Thunderbolts 2025,Kalki 2898 AD" \
  -f quality=1080p -f max_gb=8 -f conns=16 -f split=32
```
