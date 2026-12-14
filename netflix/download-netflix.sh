#!/bin/bash

# Netflix 4K Downloader
# High-throughput Netflix video downloader using yt-dlp

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/config.env"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Resolve config paths relative to the script folder so the script works
# no matter which directory it is run from
if [[ -n "$COOKIE_FILE" && "$COOKIE_FILE" != /* ]]; then
    COOKIE_FILE="$SCRIPT_DIR/${COOKIE_FILE#./}"
fi
if [[ -n "$DOWNLOAD_DIR" && "$DOWNLOAD_DIR" != /* ]]; then
    DOWNLOAD_DIR="$SCRIPT_DIR/${DOWNLOAD_DIR#./}"
fi

# Parse arguments
URL=""
QUALITY=""
SEASON=""
EPISODE=""
BROWSER=""
LIST_FORMATS=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --quality|-q)
            QUALITY="$2"
            shift 2
            ;;
        --season|-s)
            SEASON="$2"
            shift 2
            ;;
        --episode|-e)
            EPISODE="$2"
            shift 2
            ;;
        --browser|-b)
            BROWSER="$2"
            shift 2
            ;;
        --list-formats|-l)
            LIST_FORMATS=true
            shift
            ;;
        --help|-h)
            echo "Usage: $0 <netflix-url> [options]"
            echo ""
            echo "Options:"
            echo "  --quality, -q    Video quality: best, 2160, 1440, 1080, 720 (default: best)"
            echo "  --season, -s     Season number (downloads every episode of that season)"
            echo "  --episode, -e    Episode number (with --season, or alone for every season's ep N)"
            echo "  --browser, -b    Read cookies straight from a browser (chrome, safari, firefox, edge, brave, chromium, opera, vivaldi) instead of a cookie file"
            echo "  --list-formats, -l  List available formats before downloading"
            echo "  --help, -h       Show this help message"
            exit 0
            ;;
        *)
            URL="$1"
            shift
            ;;
    esac
done

# Validate URL
if [[ -z "$URL" ]]; then
    echo -e "${RED}Error: No URL provided${NC}"
    echo "Usage: $0 <netflix-url>"
    echo "Example: $0 'https://www.netflix.com/title/81234567'"
    exit 1
fi

if [[ "$URL" != *"netflix.com"* ]]; then
    echo -e "${YELLOW}Warning: URL does not look like a netflix.com link${NC}"
fi

# Validate quality
if [[ -n "$QUALITY" && ! "$QUALITY" =~ ^(best|2160|1440|1080|720|480)$ ]]; then
    echo -e "${RED}Error: Invalid quality '$QUALITY'${NC}"
    echo "Valid values: best, 2160, 1440, 1080, 720, 480"
    exit 1
fi

# Validate browser choice
if [[ -n "$BROWSER" ]]; then
    case "$BROWSER" in
        chrome|chromium|brave|edge|firefox|opera|safari|vivaldi) ;;
        *)
            echo -e "${RED}Error: Unsupported browser '$BROWSER'${NC}"
            echo "Supported: chrome, chromium, brave, edge, firefox, opera, safari, vivaldi"
            exit 1
            ;;
    esac
fi

# Check dependencies
echo -e "${BLUE}Checking dependencies...${NC}"

if ! command -v yt-dlp &> /dev/null; then
    echo -e "${RED}Error: yt-dlp not found${NC}"
    echo "Install with: brew install yt-dlp"
    exit 1
fi

if ! command -v ffmpeg &> /dev/null; then
    echo -e "${RED}Error: ffmpeg not found${NC}"
    echo "Install with: brew install ffmpeg"
    exit 1
fi

# Cookie setup: from the browser directly, or from a cookies.txt file
COOKIE_ARGS=()
if [[ -z "$BROWSER" ]]; then
    BROWSER="${COOKIES_FROM_BROWSER:-}"
fi
if [[ -n "$BROWSER" ]]; then
    echo -e "${BLUE}Reading cookies from $BROWSER...${NC}"
    COOKIE_ARGS=(--cookies-from-browser "$BROWSER")
elif [[ -f "$COOKIE_FILE" ]]; then
    if ! grep -q "NetflixId" "$COOKIE_FILE"; then
        echo -e "${YELLOW}Warning: $COOKIE_FILE does not contain NetflixId.${NC}"
        echo "The cookies may not be a logged-in Netflix session — re-export them."
    fi
    COOKIE_ARGS=(--cookies "$COOKIE_FILE")
else
    echo -e "${RED}Error: No cookies available${NC}"
    echo "Run ./extract-cookies.sh first, or pass the browser you are logged in on:"
    echo "  $0 '$URL' --browser chrome"
    exit 1
fi

echo -e "${GREEN}✓ All dependencies found${NC}"
echo ""

# Create download directory
mkdir -p "$DOWNLOAD_DIR"

# Build the format selector
# 'best' = no height cap; otherwise cap on height, with a Dolby Vision
# (vcodec dvh*) variant preferred when enabled in config.env.
# Preferred audio language is a format filter on bestaudio (the yt-dlp
# way to pick audio language), with plain bestaudio as fallback.
HEIGHT="${QUALITY:-2160}"
AUDIO_FILTER=""
if [[ -n "$PREFERRED_AUDIO_LANG" && "$PREFERRED_AUDIO_LANG" != "all" ]]; then
    AUDIO_FILTER="[language^=${PREFERRED_AUDIO_LANG}]"
fi
if [[ "$QUALITY" == "best" || -z "$QUALITY" ]]; then
    if [[ "$PREFER_DOLBY_VISION" == "true" ]]; then
        FORMAT="bestvideo[vcodec^=dvh]+bestaudio${AUDIO_FILTER}/bestvideo+bestaudio${AUDIO_FILTER}/bestvideo+bestaudio/best"
    else
        FORMAT="bestvideo+bestaudio${AUDIO_FILTER}/bestvideo+bestaudio/best"
    fi
    HEIGHT_LABEL="best"
else
    if [[ "$PREFER_DOLBY_VISION" == "true" ]]; then
        FORMAT="bestvideo[vcodec^=dvh][height<=$HEIGHT]+bestaudio${AUDIO_FILTER}/bestvideo[height<=$HEIGHT]+bestaudio${AUDIO_FILTER}/bestvideo[height<=$HEIGHT]+bestaudio/best[height<=$HEIGHT]/best"
    else
        FORMAT="bestvideo[height<=$HEIGHT]+bestaudio${AUDIO_FILTER}/bestvideo[height<=$HEIGHT]+bestaudio/best[height<=$HEIGHT]/best"
    fi
    HEIGHT_LABEL="${HEIGHT}p"
fi

# Build yt-dlp arguments
YT_DLP_ARGS=(
    "${COOKIE_ARGS[@]}"
    --format "$FORMAT"
    --merge-output-format mp4
    --output "$DOWNLOAD_DIR/$OUTPUT_TEMPLATE"
    --concurrent-fragments "$CONCURRENT_FRAGMENTS"
    --concurrent-downloads "$CONCURRENT_DOWNLOADS"
    --fragment-retries "$FRAGMENT_RETRIES"
    --retries "$RETRIES"
    --no-overwrites
    --write-subs
    --write-auto-subs
    --sub-langs "${SUB_LANGS:-en}"
    --convert-subs srt
    --embed-subs
    --embed-thumbnail
    --embed-metadata
)

# Season/episode selection: a Netflix show URL is a playlist of episodes,
# so we keep the whole playlist and filter it, instead of --no-playlist.
# Completed episodes are remembered in a download-archive file so a
# re-run skips everything already downloaded.
PLAYLIST=false
if [[ -n "$SEASON" || -n "$EPISODE" ]]; then
    PLAYLIST=true
fi

if [[ "$PLAYLIST" == "true" ]]; then
    YT_DLP_ARGS+=(
        --yes-playlist
        --ignore-errors
        --download-archive "$DOWNLOAD_DIR/.download-archive.txt"
    )
    if [[ -n "$SEASON" ]]; then
        YT_DLP_ARGS+=(--match-filters "season_number==${SEASON}")
    fi
    if [[ -n "$EPISODE" ]]; then
        YT_DLP_ARGS+=(--match-filters "episode_number==${EPISODE}")
    fi
else
    YT_DLP_ARGS+=(--no-playlist)
fi

# Add verbose if enabled
if [[ "$VERBOSE" == "true" ]]; then
    YT_DLP_ARGS+=(--verbose)
fi

# List formats if requested
if [[ "$LIST_FORMATS" == "true" ]]; then
    echo -e "${YELLOW}Available formats:${NC}"
    yt-dlp "${COOKIE_ARGS[@]}" --list-formats "$URL"
    exit 0
fi

echo -e "${BLUE}Downloading from: $URL${NC}"
echo -e "${YELLOW}Quality: $HEIGHT_LABEL${NC}"
if [[ -n "$SEASON" ]]; then echo -e "${YELLOW}Season: $SEASON${NC}"; fi
if [[ -n "$EPISODE" ]]; then echo -e "${YELLOW}Episode: $EPISODE${NC}"; fi
echo -e "${YELLOW}Output: $DOWNLOAD_DIR${NC}"
echo ""

# Download
if yt-dlp "${YT_DLP_ARGS[@]}" "$URL"; then
    echo ""
    echo -e "${GREEN}✅ Download complete!${NC}"
    echo "Files saved to: $DOWNLOAD_DIR"
else
    echo ""
    echo -e "${RED}❌ Download failed${NC}"
    echo "Common fixes:"
    echo "  - Cookies expired or wrong account: re-run ./extract-cookies.sh, or try --browser chrome"
    echo "  - Check the URL with: $0 '$URL' --list-formats"
    echo "  - Re-run the same command: completed files resume/skip automatically"
    exit 1
fi