#!/usr/bin/env python3
"""Byte-level proof for a direct URL, without ever downloading a whole film.

Fetch at most ``cap`` bytes with ``stream=True``, break early, close.  Reports
bytes read, magic hex, container, content-type, total size when the origin
declares one, and throughput (this is a *laptop* figure, ~2-3 MiB/s).

    python scripts/sweep_verify.py <url> [--cap-mib 3] [--referer URL]
"""

from __future__ import annotations

import argparse
import json
import time

from curl_cffi import requests as cffi

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def verify(url: str, cap_mib: float = 3.0, referer: str | None = None,
           use_range: bool = True) -> dict:
    cap = int(cap_mib * 2**20)
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    if use_range:
        headers["Range"] = f"bytes=0-{cap - 1}"
    t0 = time.time()
    r = cffi.get(url, headers=headers, timeout=120, stream=True,
                 allow_redirects=True, impersonate="chrome")
    note = None
    if r.status_code in (400, 416) and use_range:
        # googleusercontent 400s on Range for some blobs; retry bare and break early.
        try:
            r.close()
        except Exception:
            pass
        headers.pop("Range", None)
        note = f"Range -> {r.status_code}; retried without Range"
        t0 = time.time()
        r = cffi.get(url, headers=headers, timeout=120, stream=True,
                     allow_redirects=True, impersonate="chrome")
    buf = b""
    try:
        for chunk in r.iter_content(256 * 1024):
            if not chunk:
                continue
            buf += chunk
            if len(buf) >= cap:
                break
    finally:
        try:
            r.close()
        except Exception:
            pass
    dt = max(time.time() - t0, 0.01)
    magic = buf[:4].hex()
    if magic == "1a45dfa3":
        container = "matroska"
    elif buf[4:8] == b"ftyp":
        container = "mp4"
    elif buf[:4] == b"RIFF":
        container = "avi"
    elif buf[:3] == b"ID3":
        container = "mp3"
    else:
        container = "unknown"
    clen = r.headers.get("content-length")
    crange = r.headers.get("content-range")
    total = None
    if crange and "/" in crange:
        tail = crange.rsplit("/", 1)[-1]
        total = int(tail) if tail.isdigit() else None
    elif clen and clen.isdigit():
        total = int(clen)
    return {
        "status": r.status_code,
        "url": url[:120],
        "bytes_read": len(buf),
        "magic": magic,
        "container": container,
        "content_type": r.headers.get("content-type"),
        "content_range": crange,
        "total_bytes": total,
        "seconds": round(dt, 2),
        "mib_per_s": round(len(buf) / dt / 2**20, 2),
        "ok": container != "unknown" and len(buf) >= 1024,
        "range_note": note,
        "laptop_speed_note": "speed measured on this laptop, not a runner",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--cap-mib", type=float, default=3.0)
    ap.add_argument("--referer")
    a = ap.parse_args()
    print(json.dumps(verify(a.url, a.cap_mib, a.referer), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
