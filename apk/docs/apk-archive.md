# APK archive — crawl slowly, store in a Hugging Face bucket

`apk/scripts/apkarchive.py` + `.github/workflows/apk-archive.yml`.

Nothing is archived on a workstation. A GitHub Action wakes up, walks a couple of
listing pages, resolves a handful of apps, downloads each file to the runner,
verifies it, uploads it to the HF bucket, deletes it, and commits the state DB
back to the repo. The next run continues where this one stopped.

Bucket: **`sacreblue/apk`** (public). Override with `HF_BUCKET`.

## Storage model

| what | where | why |
|---|---|---|
| APK / XAPK bytes | HF bucket key `<source>/<YYYY-MM>/<slug>__<label>` | object storage, no repo bloat |
| public URL | `https://huggingface.co/buckets/sacreblue/apk/resolve/<key>` | direct GET, Range supported |
| index / state | `apk/archive/state.db` committed by the workflow | survives runs, diffable |
| run log | `apk/archive/runs.log` committed alongside | audit trail |
| work files | `apk/archive/work/` (gitignored) | deleted after upload |

Uploads use `HfApi.batch_bucket_files`; after each one the size is read back
from the bucket, so a truncated upload is never recorded as archived. The DB
stores `asset_tag` (prefix), `asset_name` (object key) and the sha256.

Verified round-trip (2026-12-14): 1.3 MB APK → bucket → public GET
`200, application/octet-stream`, sha256 identical to the local file, Range
`206` honoured.

## Flow

    discover   listings / sitemaps -> apps(status=new)
    resolve    app page -> direct file URL      -> files(status=pending)
    download   stream to apk/archive/work, Range-resume within the run
    verify     PK magic, size >= 64 KiB, sha256
    upload     HfApi.batch_bucket_files -> files(status=done, asset_name, sha256)
    commit     apk/archive/state.db + apk/archive/runs.log

Dedupe is by sha256: if the same bytes are already archived from any source,
the file is marked `dup` and never uploaded twice.

## Politeness knobs

| flag | default | meaning |
|---|---|---|
| `--source-schedule` | on in CI | pick the two least recently used sources |
| `--limit` | 250 | apps per run |
| `--max-gb` | 80 | hard byte cap per run |
| `--delay` | 1 s | sleep between app dispatches |
| `--concurrency` | 16 | apps processed in parallel |
| `--conns` | 12 | Range connections per file (1 = single stream) |
| `--discover-pages` | 2 | listing/sitemap pages crawled (androeed: 250 apps per page) |
| `--max-variants` | 1 | files per app (rockmods = 30 s per variant) |
| `--max-minutes` | 240 | stop before the runner's 6 h limit |
| `--max-attempts` | 3 | then the app is parked as failed |

A disk guard aborts the run below 2 GiB free.

## Throughput

Measured on run 13 (2026-12-14, 4 sources): the fast sources (an1, liteapks,
apkvision) uploaded **93 files / 22.7 GB in 141 s (~161 MB/s)**. The run then
spent another 44 minutes on rockmods, which yielded 13 files because every app
pays its ~30 s counter. That tail, not the network, set the 47-minute wall time.

Since then:

- fast sources get 6 lanes each (`SOURCE_LIMITS`), `--concurrency` defaults to 16
- rockmods is capped at 8 apps and a 15-minute slice per run
  (`SOURCE_APP_CAP`, `SOURCE_MINUTES`) so it cannot hold a run open
- every source logs `source <name> done: dl=… up=… fail=… <bytes> in Ns`
- every file logs its own download and upload MB/s
- 429s honour `Retry-After` in both segmented and single-stream downloads
- bucket uploads retry 4 times (5/10/15 s) and fail fast on 401/403
- run caps raised to 250 apps / 80 GiB four times a day; `--conns` 12 with a
  global 256-segment semaphore (`SEG_SEM`)

Per-source ceilings measured 2026-12-14 with per-file timing: the runner link
is not the bottleneck (uploads reached 368 MB/s; median 87 MB/s). 5play
bursts at ~110 MB/s aggregate. androeed throttles hard per IP: short bursts
hit ~30 MB/s aggregate, but a sustained 20-file batch at 6 lanes x 12 conns
managed only 11.3 GB in 1000 s (~11 MB/s, slowest file 1.9 MB/s), while a
single file alone pulled 29.7 MB/s at 16 conns. More streams do not help
that source — they tighten the throttle — so androeed runs 3 lanes
(`SOURCE_LIMITS`) and its queue simply drains at origin speed.
an1/liteapks/apkvision remain the fast lane (~160 MB/s aggregate).

## Sources

| source | discovery | resolution | CI? |
|---|---|---|---|
| an1 | `/games/page/N`, `/programmy/page/N` | static dw page | yes |
| rockmods | `/apps?page=N`, `/games?page=N` | zdrive 7-stage, 3 × 10 s | yes (slow) |
| apkvision | sitemap index → `post-sitemap*.xml` | static anchor | yes |
| liteapks | `/apps?page=N`, `/games?page=N` | token + referer | yes |
| modyolo | `/apps/page/N` | direct anchors | **only with a residential proxy** |
| 5play | `/en/android/apps/page/N` (24/page) | download page -> R2/5playdisk link | yes |
| androeed | `sitemap-apps-N.xml` (250 apps/page) | `/download?id` -> p.androeed.io token | yes |
| fdroid | `sitemap.xml` (5,145 packages, one fetch) | `index-v1.json` (cached per process, sha256 hints) -> `repo/` APK (direct) | yes |

5play and androeed are cookie-free and serve Range-capable files. Their
catalogs are large (5play ~1,080 apps + ~28k games; androeed 22,133 apps),
so discovery stays on the newest slice: 5play's first listing pages and
androeed's first 250 sitemap entries per `--discover-pages` unit.

modyolo's file host needs a `cf_clearance` bound to the IP and UA that minted
it. A runner cannot borrow a workstation cookie (see
`clearance-notes.md`), so the source is skipped unless
`--allow-modyolo` is set and `MODYOLO_COOKIE` comes from the same egress.

## Central mode (multi-worker)

Git-committed `state.db` works for one CI worker at a time. For parallel
ingestion — GitHub Actions plus any VM/laptop pulling work — run the central
server. It owns the one canonical database, commits every worker report
immediately (SQLite WAL over HTTP), and hands out work under leases, so no
two workers ever process the same app and a crashed worker's apps flow back
into the queue on their own.

```bash
# one-time: seed from the repo state, then serve (token auto-generated to
# <db>.token, 0600, printed once)
mkdir -p ~/apk-central && cp apk/archive/state.db ~/apk-central/state.db
python3 apk/scripts/central.py serve --db ~/apk-central/state.db \
    --host 0.0.0.0 --port 8765
```

### Cloudflare Worker + D1 (deployed instance)

The canonical deployment is a Cloudflare Worker fronting a D1 database —
same API as `central.py`, no server process to babysit, HTTPS from anywhere.

- Worker: `apk/worker/index.js` · config: `apk/wrangler.toml` (D1 binding `DB`)
- Schema: `apk/worker/schema.sql` · Seed/resync: `apk/scripts/d1_seed.py`

```bash
cd apk
wrangler d1 execute apk-central --remote --file=worker/schema.sql   # once
python3 scripts/d1_seed.py --db archive/state.db --out /tmp/d1seed  # snapshot git state
for f in /tmp/d1seed/*.sql; do wrangler d1 execute apk-central --remote --file="$f"; done
printf %s "$CENTRAL_TOKEN" | wrangler secret put CENTRAL_TOKEN
wrangler deploy
```

Re-run the seed step after any git-mode run finishes to resync D1 (only
while no leases are active). GitHub Actions joins as a node by setting repo
variable `CENTRAL_URL` (the `*.workers.dev` URL) and secret
`CENTRAL_TOKEN` — but set `CENTRAL_URL` only once the seed is current: the
workflow skips its git state commit whenever the variable is present, so an
in-flight git-mode run would silently lose its final state commit.
`central.py` remains as a self-hosted fallback with identical semantics.

### Beast mode (VPS workers)

GitHub's ephemeral runners get the polite profile (16 lanes, 250 apps /
80 GiB per run, 4 runs/day). A VPS is yours to saturate, so workers there
run `--beast`: 64-way concurrency, 16 Range connections per file, per-source
lanes up to 24 (androeed stays at 6 — its origin throttle tightens with
parallelism; rockmods stays counter-bound), uncapped batch size/time, and a
claim loop that keeps pulling batches until the queue drains, then exits.

Scripts live in this repo; the VPS pulls the latest on every invocation:

```bash
curl -fsSL https://raw.githubusercontent.com/angel2rider/archive/main/apk/scripts/vps-worker.sh | bash -s -- --sources fdroid,5play
```

The launcher clones to `~/apk-archive` (or fast-forwards it, discarding
local git state files — central mode makes the server DB the truth) and
stages downloads in `/tmp/apk-archive-work` (`$APK_WORKDIR`) rather than
the repo disk, which is often the small volume on codespaces/containers,
installs deps, checks `CENTRAL_TOKEN`/`HF_TOKEN`, and execs
`apkarchive.py run --beast ...`. Extra run args pass through after `--`.
Set `APK_PROFILE=vps` instead of `--beast` if you prefer env-only config.

Any worker is then a single command (VM, laptop, scheduled job):

```bash
CENTRAL_URL=https://your-vm:8765 CENTRAL_TOKEN=<token> \
  python3 apk/scripts/apkarchive.py run --sources fdroid,5play --limit 250
```

- **Claiming/resume**: `run` leases its whole batch (30 min TTL, heartbeat
  every 4 min). Lease state lives in a one-row-per-batch `leases` table, so
  a heartbeat costs **1 write**, not 1 per app — per-app heartbeats plus
  per-batch re-discovery were what blew D1's free daily write quota
  (100k rows/day) on 2026-12-15. Discover is read-first (unchanged rows are
  never rewritten) and loops discover once per invocation. Total write cost
  per app is ~5 (claim, attempt, resolve, file result, finish), so draining
  the remaining ~5k-app queue costs ~25k writes *in total*.
  Attempts, resolved files, and per-file results are reported
  as they happen and are durable server-side instantly. On clean exit,
  unfinished apps are released; on a hard kill their leases expire (<=30 min)
  and they re-enter the queue as `ready` (resume pending files) or `new`.
- **GitHub Actions as a node**: set repo variable `CENTRAL_URL` and secret
  `CENTRAL_TOKEN`. The workflow then skips the git state commit (the server
  is the record) and the summary/status read central.
- **Reachability**: GitHub-hosted runners can only reach a public URL, so
  front the server with TLS (reverse proxy, or `central.py serve --cert
  ... --key ...`). Without `CENTRAL_URL`, everything falls back to the
  local git-committed `state.db` unchanged.

## Setup

1. Push the repo; the workflow appears as **apk-archive**.
2. Add secret `HF_TOKEN` (write access to the bucket).
   Optional repo variable `HF_BUCKET` if you move off `sacreblue/apk`.
3. Settings → Actions → General → Workflow permissions: **Read and write**
   (needed only to commit `apk/archive/state.db`).
4. Run it: **Actions → apk-archive → Run workflow**, or
   `gh workflow run apk-archive -f sources=apkvision -f limit=3 -f max_gb=2`.

A missing `HF_TOKEN` fails the run before any download (the *Check HF access*
step), so a misconfigured secret cannot look like a successful empty run.

Schedule is `17 */6 * * *` (four runs a day, 80 GiB cap each).

Downloads are parallel at two levels: `--concurrency` apps at once (with a
per-source lane cap from `SOURCE_LIMITS`: 6 for the fast sources, liteapks 4,
rockmods 2) and `--conns` HTTP Range connections per
file. Sources that ignore Range fall back to a single stream automatically.
State uses SQLite WAL with one short-lived connection per write; the CI commit
step checkpoints the WAL before committing `state.db`, and apps left
`ready` by an interrupted run are picked up again.

### Targeted CI test

    gh workflow run apk-archive -f sources=apkvision -f only=<slug> -f limit=1 \
        -f discover_pages=0 -f delay=0 -f dry_run=true

`--only` needs the app to be `new` or `failed`; reset it first if it is already
done. Drop `dry_run` to exercise download + upload + state commit for real.

## Local smoke test (uploads for real)

    export HF_TOKEN=...
    .venv/bin/python apk/scripts/apkarchive.py status
    .venv/bin/python apk/scripts/apkarchive.py discover --sources apkvision --discover-pages 1
    .venv/bin/python apk/scripts/apkarchive.py run --sources apkvision --limit 1 \
        --no-discover --delay 0

Add `--no-upload` to resolve/download without writing to the bucket (that is a
test mode: rows get `done` with no `asset_name`, and CI would archive them later).

## Operating

    python3 apk/scripts/apkarchive.py status      # apps, files, archived bytes, bucket totals

    .venv/bin/python -c "from huggingface_hub import list_bucket_tree; \
      print([f.path for f in list_bucket_tree('sacreblue/apk')][:20])"

Recovery: a failed file keeps `last_error` and retries until `--max-attempts`.
Force a full re-resolve:

    sqlite3 apk/archive/state.db "delete from files where app_id=(select id from apps where slug='x')"
    sqlite3 apk/archive/state.db "update apps set status='new', attempts=0 where slug='x'"

Re-upload a file that exists on disk but is missing from the bucket: put the file
under `apk/archive/work/<source>/` and call `bucket_upload(path, key)` directly, or
just clear the row and let the next run redo it.

### Token storage (2026-12-27)

The central bearer token lives OUTSIDE the repo (never commit it —
this repo is public). Canonical copy on this machine:
`~/.local/secure/apk-central.env` (0600, `CENTRAL_URL` + `CENTRAL_TOKEN`),
with the bare value in `~/.local/secure/apk-central.token`. The same
value is set as the Cloudflare Worker secret `CENTRAL_TOKEN` and the
GitHub repo secret `CENTRAL_TOKEN` on `angel2rider/archive`. Rotate with:

```bash
TOKEN=$(openssl rand -hex 24)
printf 'CENTRAL_TOKEN=%s\nCENTRAL_URL=https://apk-central.thegt1255.workers.dev\n' "$TOKEN" > ~/.local/secure/apk-central.env
printf %s "$TOKEN" | (cd apk && wrangler secret put CENTRAL_TOKEN)
gh secret set CENTRAL_TOKEN --repo angel2rider/archive --body "$TOKEN"
```

Nodes restart with `set -a; source ~/.local/secure/apk-central.env; set +a`
before running the launcher.
