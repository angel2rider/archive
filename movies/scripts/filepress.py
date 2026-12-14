"""FilePress / FileBee link resolution.

Status: the *prefix* of the chain works over plain HTTP; the final hop into bytes does
not, and this module says so instead of pretending (see ``direct_url``).

What is known to work (verified 2026-12-12 against ``new5.filepress.lat``/``new2.filepress.baby``):

    GET  /api/file/get/<file_id>                      -> metadata (name, size, mimeType, videoFileDetails)
    POST /api/file/downlaod/  {id, method, captcha}   -> {"data": "<24 hex downloadId>"}

What does not work:

    POST /api/file/downlaod/  {id: <downloadId>, method: "indexDownlaod", captchaValue: null}
        -> {"status": false, "statusCode": 400, "err": "INDEX_CLONE_FAILED"}

The confirm page (``/download/<name>?d=<downloadId>&m=indexDownlaod``) makes exactly that
call and expects the server to answer with the file URL. For an anonymous client the
server refuses at the clone step — the "index" method copies the file into a Google Drive
identity that we do not have. Adding ``asJob``/``poll``, a real browser UA, matching
Referer/Origin, or re-minting does not change the answer.

Two other routes exist and both are blocked behind Cloudflare Turnstile:

    method "cloudR2Downlaod"  -> CHALLENGE_REQUIRED + attemptId
        POST /api/downloads/attempts                     {fileId, method, idempotencyKey}
        POST /api/downloads/attempts/<id>/challenge      {token}     <- needs Turnstile
        POST /api/downloads/attempts/<id>/link           {}          <- returns downloadUrl
    method "dotFlixDownlaod"  -> https://new3.dotflix.shop/share/<sharingCode>
        the share page calls POST https://dt2.dotflix.website/api/extract-download
        {sharingCode, filepressProof}  -> 403 until the page completes its own
        verification and puts a proof token in the URL fragment.

Environment note that cost the most time: in this sandbox Chrome pages are force-closed
after ~25-30 s even on ``https://example.com`` (verified with a control run), so any
solution that depends on a long-lived interactive page is unreliable here regardless of
the site.

Usage:

    python -m scripts.filepress meta <file_id>
    python -m scripts.filepress mint <file_id>
    python -m scripts.filepress probe <url>          # Range-check any candidate URL
"""

from __future__ import annotations

import json
import sys

from curl_cffi import requests as http

BASE = "https://new5.filepress.lat"
ALT_BASE = "https://new2.filepress.baby"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
RANGE = "bytes=0-3145727"  # 3 MiB is enough to prove identity, never the whole film


class FilePressError(RuntimeError):
    """The service answered, but refused."""


def _session(base: str = BASE) -> http.Session:
    s = http.Session(impersonate="chrome")
    s.headers.update({"User-Agent": UA, "Accept": "application/json, text/plain, */*"})
    return s


def file_meta(file_id: str, base: str = BASE) -> dict:
    """Metadata for a file id. Raises FilePressError if the service refuses."""
    r = http.get(f"{base}/api/file/get/{file_id}", impersonate="chrome", timeout=30,
                 headers={"User-Agent": UA})
    r.raise_for_status()
    payload = r.json()
    if not payload.get("status"):
        raise FilePressError(f"file/get refused: {payload}")
    return payload["data"]


def mint_download_id(file_id: str, method: str = "indexDownlaod", base: str = BASE) -> str:
    """Exchange a file id for a 24-hex downloadId.

    The body must carry ``captchaValue: None`` and the request must carry a Referer on
    the file page; without the Referer the endpoint answers 500 "Internal Server Error".
    """
    s = _session(base)
    r = s.post(
        f"{base}/api/file/downlaod/",
        json={"id": file_id, "method": method, "captchaValue": None},
        headers={"Referer": f"{base}/file/{file_id}", "Origin": base,
                 "Content-Type": "application/json"},
        timeout=40,
    )
    payload = r.json()
    if not payload.get("status") or not isinstance(payload.get("data"), str):
        raise FilePressError(f"mint refused ({method}): {payload}")
    return payload["data"]


def finish_download(download_id: str, method: str = "indexDownlaod", base: str = BASE) -> dict:
    """The confirm-page call. Returns the raw payload — for indexDownlaod this is the
    refusal {"err": "INDEX_CLONE_FAILED"} for anonymous clients."""
    s = _session(base)
    r = s.post(
        f"{base}/api/file/downlaod/",
        json={"id": download_id, "method": method, "captchaValue": None},
        headers={"Referer": f"{base}/download/x?d={download_id}&m={method}", "Origin": base},
        timeout=60,
    )
    return r.json()


def direct_url(file_id: str) -> str:
    """Final HTTPS URL that Range-serves real bytes.

    NOT IMPLEMENTED — no such URL is reachable without a credential we do not have.

    Evidence chain (all reproducible):

    1. ``mint_download_id`` works: indexDownlaod -> 24-hex downloadId.
    2. ``finish_download(download_id)`` -> ``{"err": "INDEX_CLONE_FAILED"}``. The server
       tries to clone the file into a Google Drive identity; anonymous callers have none.
       ``asJob``/``poll`` variants, matching Referer/Origin, and re-minting all fail the
       same way.
    3. ``cloudR2Downlaod`` -> ``CHALLENGE_REQUIRED`` with a Cloudflare Turnstile sitekey
       (0x4AAAAAAFryXkBGtj-hJ--N). The link only appears after
       ``/api/downloads/attempts/<id>/challenge`` accepts a Turnstile token.
    4. ``dotFlixDownlaod`` -> a share page whose ``extract-download`` call needs a
       ``filepressProof`` minted by that page's own verification.

    The only remaining path is solving Turnstile (or holding a Google session), which is
    a credential/captcha problem, not an HTTP sequence. Wire one of those in here and the
    rest of this module already does the work.
    """
    raise NotImplementedError(
        "FilePress has no anonymous direct link: indexDownlaod ends in "
        "INDEX_CLONE_FAILED, and cloudR2Downlaod/dotFlixDownlaod are gated by Cloudflare "
        "Turnstile. See docs/filepress-chain.md for the full evidence."
    )


def probe(url: str) -> dict:
    """Range-check any candidate URL: status, byte count, magic bytes, content type."""
    r = http.get(url, impersonate="chrome", timeout=60, headers={"Range": RANGE},
                 allow_redirects=True)
    body = r.content
    magic = body[:4]
    kind = ("matroska" if magic == b"\x1aE\xdf\xa3"
            else "mp4" if b"ftyp" in body[:64]
            else "html" if body.lstrip()[:9].lower() == b"<!doctype"
            else "other")
    return {
        "status": r.status_code,
        "bytes": len(body),
        "content_type": r.headers.get("content-type"),
        "kind": kind,
        "final_url": r.url,
        "ok": kind in ("matroska", "mp4") and len(body) > 2 * 1024 * 1024,
    }


def _main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, arg = argv[1], argv[2] if len(argv) > 2 else ""
    if cmd == "meta":
        print(json.dumps(file_meta(arg), indent=1)[:2000])
    elif cmd == "mint":
        did = mint_download_id(arg)
        print(f"downloadId={did}")
        print(json.dumps(finish_download(did), indent=1))
    elif cmd == "probe":
        print(json.dumps(probe(arg), indent=1))
    else:
        print(f"unknown command {cmd}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
