#!/bin/bash
# HDHub4u timer/redirect bypass - shortcut wrapper around hdhub4u_bypass.py
#
# Examples:
#   ./bypass-hdhub4u.sh list    "https://new17.hdhub4u.cl/jailer-2-2026-hindi-webrip-full-movie/"
#   ./bypass-hdhub4u.sh 4k      "https://new17.hdhub4u.cl/jailer-2-2026-hindi-webrip-full-movie/"
#   ./bypass-hdhub4u.sh 1080p   "https://new17.hdhub4u.cl/jailer-2-2026-hindi-webrip-full-movie/"
#   ./bypass-hdhub4u.sh grab4k  "https://new17.hdhub4u.cl/jailer-2-2026-hindi-webrip-full-movie/"
#   ./bypass-hdhub4u.sh link    "https://hubdrive.blog/file/2286128661"

set -e
cd "$(dirname "$0")"

PY=python3
SCRIPT=hdhub4u_bypass.py

usage() {
    cat << EOF
HDHub4u bypass wrapper

Usage: $(basename "$0") <command> <url>

Commands:
  list              list every quality with all direct links
  4k                resolve only 4K (2160p) links
  1080p             resolve only 1080p links
  720p              resolve only 720p links
  grab4k            resolve 4K and download the fastest direct link
  grab1080p         resolve 1080p and download the fastest direct link
  link <server-url> resolve one hubdrive/hubcloud/hubcdn URL
  interactive       pick a quality from a menu and download it

Examples:
  $(basename "$0") list "https://new17.hdhub4u.cl/jailer-2-2026-hindi-webrip-full-movie/"
  $(basename "$0") grab4k "https://new17.hdhub4u.cl/jailer-2-2026-hindi-webrip-full-movie/"
  $(basename "$0") link "https://hubdrive.blog/file/2286128661"
EOF
}

cmd="${1:-}"
url="${2:-}"

case "$cmd" in
    list)          $PY "$SCRIPT" -l "$url" ;;
    4k)            $PY "$SCRIPT" -q 4K "$url" ;;
    1080p)         $PY "$SCRIPT" -q 1080p "$url" ;;
    720p)          $PY "$SCRIPT" -q 720p "$url" ;;
    grab4k)        $PY "$SCRIPT" -q 4K -d "$url" ;;
    grab1080p)     $PY "$SCRIPT" -q 1080p -d "$url" ;;
    grab720p)      $PY "$SCRIPT" -q 720p -d "$url" ;;
    link)          $PY "$SCRIPT" -b "$url" ;;
    interactive)   $PY "$SCRIPT" -i -d "$url" ;;
    *)             usage; exit 1 ;;
esac
