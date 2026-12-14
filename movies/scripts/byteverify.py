#!/usr/bin/env python3
"""Byte verification: prove a resolved URL serves real video, without downloading it.

Shared by every `site_*.py` in this repo.  Two hard rules from the brief:

  * never fetch the whole file - the budget is 2-4 MiB, and we close the socket
    as soon as it is spent (several hosts ignore Range and stream from byte 0);
  * trust the magic bytes, not the extension.

    Matroska / WebM : 1a 45 df a3  at offset 0
    MP4 / MOV       : "ftyp"        at offset 4

Usage as a module::

    from byteverify import verify
    r = verify(url, headers={"Referer": page})
    r["ok"], r["container"], r["bytes_read"], r["speed_mib_s"]

CLI::

    python scripts/byteverify.py <url> [--referer URL] [--budget 3145728]
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from curl_cffi import requests as http

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

MKV_MAGIC = b"\x1aE\xdf\xa3"
DEFAULT_BUDGET = 3 * 1024 * 1024          # 3 MiB: enough for moov-less mkv head


def container_of(head: bytes) -> str | None:
    """Classify the first bytes as a video container, or None."""
    if head.startswith(MKV_MAGIC):
        return "matroska"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12].decode("ascii", "replace").strip()
        return f"mp4({brand})" if brand else "mp4"
    if head.startswith(b"RIFF") and head[8:12] == b"AVI ":
        return "avi"
    if head.startswith(b"FLV\x01"):
        return "flv"
    if head.lstrip()[:15].lower().startswith(b"<!doctype html"):
        return "html"
    return None


def verify(url: str, *, headers: dict | None = None, budget: int = DEFAULT_BUDGET,
           timeout: int = 60, want_range: bool = True) -> dict:
    """Stream at most ``budget`` bytes and report what they are.

    Returns a dict with: ok, status, container, magic_hex, bytes_read,
    total_size, content_type, speed_mib_s, elapsed_s, note.
    """
    hdrs = {"User-Agent": UA, "Accept": "*/*"}
    hdrs.update(headers or {})
    if want_range:
        hdrs.setdefault("Range", f"bytes=0-{budget - 1}")

    out = {"url": url, "ok": False, "bytes_read": 0, "container": None,
           "magic_hex": "", "total_size": None, "content_type": None,
           "speed_mib_s": 0.0, "elapsed_s": 0.0, "status": None, "note": ""}

    t0 = time.time()
    head = b""
    try:
        with http.Session(impersonate="chrome").stream(
                "GET", url, headers=hdrs, timeout=timeout) as r:
            out["status"] = r.status_code
            out["content_type"] = r.headers.get("content-type", "")
            cr = r.headers.get("content-range") or ""
            if "/" in cr:
                tail = cr.rsplit("/", 1)[-1]
                if tail.isdigit():
                    out["total_size"] = int(tail)
            elif r.headers.get("content-length") and r.status_code == 200:
                out["total_size"] = int(r.headers["content-length"])
            if r.status_code >= 400:
                out["note"] = f"HTTP {r.status_code}"
                return out
            for chunk in r.iter_content(65536):
                if not chunk:
                    continue
                head += chunk
                out["bytes_read"] += len(chunk)
                if len(head) >= budget:
                    break            # close the socket before the file arrives
    except Exception as e:  # noqa: BLE001
        out["note"] = f"{type(e).__name__}: {e}"[:200]
    finally:
        out["elapsed_s"] = round(time.time() - t0, 2)
        if out["elapsed_s"] > 0:
            out["speed_mib_s"] = round(out["bytes_read"] / 1048576 / out["elapsed_s"], 2)

    head = head[:budget]
    out["magic_hex"] = head[:16].hex()
    out["container"] = container_of(head)
    if not out["note"]:
        if out["container"] in (None, "html"):
            out["note"] = f"not a video container (head={head[:24]!r})"
        elif out["bytes_read"] < 65536:
            out["note"] = "suspiciously short body"
    out["ok"] = out["container"] not in (None, "html") and out["bytes_read"] >= 65536
    out["head_product"] = out.get("head_product")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="byte-verify a direct video URL")
    ap.add_argument("url")
    ap.add_argument("--referer")
    ap.add_argument("--budget", type=int, default=DEFAULT_BUDGET)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    hdrs = {"Referer": a.referer} if a.referer else {}
    r = verify(a.url, headers=hdrs, budget=a.budget)
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        gb = f"{r['total_size'] / 1073741824:.2f} GiB" if r["total_size"] else "?"
        print(f"status      {r['status']}  {r['content_type']}")
        print(f"container   {r['container']}   magic {r['magic_hex']}")
        print(f"read        {r['bytes_read']:,} B of {gb}   ({r['speed_mib_s']} MiB/s, laptop)")
        print(f"verdict     {'OK' if r['ok'] else 'FAIL'} {r['note']}")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
