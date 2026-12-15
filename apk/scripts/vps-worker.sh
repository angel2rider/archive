#!/usr/bin/env bash
# apk-archive VPS worker launcher.
#
#   curl -fsSL https://raw.githubusercontent.com/angel2rider/archive/main/apk/scripts/vps-worker.sh | bash -s -- [run args...]
#
# First run clones the repo into the current folder (./apk-archive, or the
# folder itself when already inside this repo); every run
# fast-forwards it to the latest main, installs deps, then execs the
# archiver in --beast mode against the central Cloudflare worker until the
# queue drains. Local git state files are reset before each pull: in
# central mode the server DB is the truth, never the checkout.
#
# Required env: CENTRAL_TOKEN, HF_TOKEN (unless --no-upload is passed).
set -euo pipefail

REPO_URL="${APK_REPO_URL:-https://github.com/angel2rider/archive.git}"
# Start in the folder you run this from: reuse it if it already is this repo,
# otherwise clone into ./apk-archive beneath it. $APK_HOME overrides both.
if [ -z "${APK_HOME:-}" ]; then
  if [ -d ".git" ] && git remote get-url origin 2>/dev/null | grep -q "angel2rider/archive"; then
    APK_HOME="$PWD"
  else
    APK_HOME="$PWD/apk-archive"
  fi
fi
# Downloads stage here (segments + concat peak at ~2x file size); /tmp is
# the big disk on codespaces/containers whose repo volume is small.
export APK_WORKDIR="${APK_WORKDIR:-/tmp/apk-archive-work}"
export CENTRAL_URL="${CENTRAL_URL:-https://apk-central.thegt1255.workers.dev}"
mkdir -p "$APK_WORKDIR"

case " $* " in
  *" --no-upload "*) ;;
  *) [ -n "${HF_TOKEN:-}" ] || { echo "error: HF_TOKEN is not set (needed to upload binaries to the bucket)" >&2; exit 1; } ;;
esac
case " $* " in
  *" --central-token "*) ;;
  *) [ -n "${CENTRAL_TOKEN:-}" ] || { echo "error: CENTRAL_TOKEN is not set" >&2; exit 1; } ;;
esac

command -v git >/dev/null || { echo "error: git is required" >&2; exit 1; }
command -v python3 >/dev/null || { echo "error: python3 is required" >&2; exit 1; }

if [ -d "$APK_HOME/.git" ]; then
  git -C "$APK_HOME" checkout -- apk/archive/runs.log apk/archive/state.db 2>/dev/null || true
  rm -f "$APK_HOME"/apk/archive/state.db-wal "$APK_HOME"/apk/archive/state.db-shm
  git -C "$APK_HOME" pull --ff-only
elif [ -e "$APK_HOME" ] && [ -n "$(ls -A "$APK_HOME" 2>/dev/null)" ]; then
  echo "error: $APK_HOME exists and is not this repo's clone; empty it or set APK_HOME" >&2
  exit 1
else
  git clone "$REPO_URL" "$APK_HOME"
fi

cd "$APK_HOME"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt

echo "apk-archive VPS worker: $APK_HOME (central: $CENTRAL_URL)"
exec .venv/bin/python apk/scripts/apkarchive.py run --beast "$@"