# Media tooling

Four independent projects that used to share one flat folder. Each has its own
README or docs; this file is just the map.

| Project | What it does | Start here |
|---|---|---|
| **netflix/** | 4K Netflix downloads with yt-dlp + cookie auth | [`netflix/README.md`](netflix/README.md) |
| **movies/** | HDHub4u bypass, HDHub agent, hdtui, a.111477 queue | [`movies/README.md`](movies/README.md) |
| **apk/** | slow, resumable APK archiver → Hugging Face bucket | [`apk/docs/apk-archive.md`](apk/docs/apk-archive.md) |
| **mediares/** | one adapter per media source (Archive.org, Jellyfin, direct) | [`mediares/MEDIARES.md`](mediares/MEDIARES.md) |

## Layout

```text
netflix/     download scripts + config.env
movies/      movie resolvers, Rust TUI, queue, site probes
  docs/      chain notes, a111477 guide, CI harness
  scripts/   adapters + pipeline helpers
apk/         APK archiver
  archive/   state.db + runs.log (committed by CI)
  docs/      source chains + operations
  scripts/   archiver + per-site resolvers
mediares/    package + CLI
.github/     apk-archive.yml (daily), download-test.yml + hdhub-download-test.yml (manual)
```

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

`apk/` needs `curl_cffi` and `huggingface_hub`; `movies/` needs `curl_cffi`
(and `aria2` for fast downloads); `mediares/` needs `requests`.

## Automation

- **apk-archive** — daily `17 3 * * *`, drains the queue into the bucket
  `sacreblue/apk`. Needs the `HF_TOKEN` repo secret and, optionally, the
  `HF_BUCKET` repo variable. State is committed back to `apk/archive/`.
- **download-test** — manual end-to-end movie check on a runner (Cloudflare
  solve → download → ffprobe decode → delete). Runs from `movies/`.
- **hdhub-download-test** — manual end-to-end HDHub4u check as a matrix of
  movie titles: timerless resolve, aria2c at max connections, then verified
  as complete playable films and deleted. Runs from `movies/`; see
  `movies/docs/README.ci.md`.

## Notes

- Binaries never go into git: APKs live in the HF bucket, movies are downloaded
  to `movies/downloads/` and ignored.
- The APK bucket is public, so archived APKs are readable at
  `https://huggingface.co/buckets/sacreblue/apk/resolve/<key>`.