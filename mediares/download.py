"""Save a resolved link: aria2c when it is installed, curl when it is not.

Only that part is shared — the byte-moving, which really is the same for every
source. Everything about *where* the link came from stayed in its adapter.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from urllib.parse import unquote, urlparse

UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name, fallback="download"):
    name = unquote(name or "").strip().replace("\n", " ")
    name = UNSAFE.sub("_", name).strip(" .")
    return name[:180] or fallback


def guess_name(link):
    """The server's own name for the file, else the URL's last path segment."""
    path = urlparse(link.url).path.rstrip("/")
    base = os.path.basename(path) if path else ""
    if not base or "." not in base:
        base = link.label if link.label and "." in link.label else ""
    return safe_name(base or "download")


def fetch(link, out_dir="./downloads", jobs=16, timeout=None, verbose=False):
    """Download one link. Returns (ok, path_or_reason)."""
    os.makedirs(out_dir, exist_ok=True)
    name = guess_name(link)
    target = os.path.join(out_dir, name)

    if shutil.which("aria2c"):
        cmd = ["aria2c", "-x", str(jobs), "-s", str(jobs), "-k", "1M",
               "--continue=true", "--auto-file-renaming=false",
               "--summary-interval=0",
               "--console-log-level=info" if verbose else "--console-log-level=warn"]
        if not verbose:
            cmd += ["--show-console-readout=false", "--quiet=true"]
        cmd += ["-d", out_dir, "-o", name]
        for k, v in (link.headers or {}).items():
            cmd += ["--header", f"{k}: {v}"]
        cmd.append(link.url)
    elif shutil.which("curl"):
        cmd = ["curl", "-fL", "--retry", "3", "-C", "-", "-o", target, link.url]
        for k, v in (link.headers or {}).items():
            cmd += ["-H", f"{k}: {v}"]
    else:
        return False, "need aria2c or curl (brew install aria2)"

    try:
        proc = subprocess.run(cmd, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return False, "timed out"
    except OSError as exc:
        return False, f"could not start downloader: {exc}"

    if proc.returncode != 0:
        return False, f"downloader exited {proc.returncode}"
    if not os.path.exists(target):
        # aria2c names the file after the server's Content-Disposition
        candidates = [
            os.path.join(out_dir, n) for n in os.listdir(out_dir)
            if os.path.getsize(os.path.join(out_dir, n)) > 0
            and os.path.getmtime(os.path.join(out_dir, n)) >= os.path.getmtime(out_dir)
        ]
        if not candidates:
            return False, "downloader reported success but wrote no file"
        target = max(candidates, key=os.path.getmtime)
    return True, target
