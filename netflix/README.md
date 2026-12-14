# Netflix downloader

4K Netflix downloads through yt-dlp, authenticated with browser cookies. A
download archive makes season re-runs resumable.

> yt-dlp lists Netflix as an unsupported site (DRM). What you can fetch depends
> on your account, cookies and extractor chain — check with `--list-formats`.

## Quick start

```bash
cd netflix
./setup.sh                 # Homebrew + yt-dlp + ffmpeg
./extract-cookies.sh       # writes netflix-cookies.txt
# or skip the file and read cookies from the browser:
./download-netflix.sh "https://www.netflix.com/title/81234567" --browser chrome
```

```bash
./download-netflix.sh "https://www.netflix.com/title/81234567"
./download-netflix.sh "https://www.netflix.com/title/81234567" --quality 2160
./download-netflix.sh "https://www.netflix.com/title/81234567" --season 1
./download-netflix.sh "https://www.netflix.com/title/81234567" --season 1 --episode 3
./download-netflix.sh "https://www.netflix.com/title/81234567" --list-formats
```

Paths in `config.env` (`COOKIE_FILE`, `DOWNLOAD_DIR`) are relative to this
folder, so the scripts work from any working directory.

## Configuration

Edit `netflix/config.env`:
- `DOWNLOAD_DIR` — output folder (default `./downloads`)
- `DEFAULT_QUALITY` — `best`, `2160`, `1440`, `1080`, `720`, `480`
- `PREFER_DOLBY_VISION`, `PREFERRED_AUDIO_LANG`, `SUB_LANGS`
- `CONCURRENT_FRAGMENTS`, `CONCURRENT_DOWNLOADS`
- `COOKIE_FILE`, `COOKIES_FROM_BROWSER`, `VERBOSE`

## Files

```text
netflix/
├── download-netflix.sh   # main downloader
├── extract-cookies.sh    # Chrome/Safari cookie extraction
├── setup.sh              # dependency installer
└── config.env            # all defaults
```

## Troubleshooting

- **No video found** — cookies expired; re-run `./extract-cookies.sh`.
- **DRM protected** — yt-dlp cannot remove DRM; check `--list-formats`.
- **Slow downloads** — raise `CONCURRENT_FRAGMENTS` in `config.env`.