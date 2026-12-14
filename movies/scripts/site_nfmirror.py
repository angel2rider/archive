"""nfmirror (``tv.imgcdn.kim/newtv``) -> HLS playlist + audio + subtitles. No browser.

Registry entry ``https://tv.imgcdn.kim/newtv`` returns ``403`` (Apache directory-index
denial) to every UA and to VLC/curl alike. It is not bot protection: the document root is
a PHP app and BF-fuzzing ``.php`` names finds the JSON API underneath.

    GET /newtv/search.php?s=<query>       -> {"searchResult":[{"id","t"},…]}
    GET /newtv/main.php                   -> 29 rails {"ids":"a,b,c,…","cate":…}, 389 unique ids
    GET /newtv/player.php?id=<nflxId>     -> {"video_link":".../hls/nf/<id>.m3u8", …}
    GET <video_link>                      -> master .m3u8

Everything needs ``Referer: https://net89.cc/`` (that is the ``img_referer`` field the API
itself returns). No token, no cookie, no user token (``"usertoken":"none"``), no DRM — there
is no ``#EXT-X-KEY`` anywhere.

**Read before using.** The *video* is a stub: every id's master playlist points at
``files/220884/…`` and that is the only asset the CDN holds (neighbouring internal ids all
404). The playlist is 60 segments / 600 s with ``#EXT-X-ENDLIST``, and the three "quality"
rungs are byte-identical 1280x720 H.264 with **no audio track** (PID histogram: 100 % of
packets are PID 256). So ``video_link`` yields ten silent minutes of the same clip for
every title.

What *is* real and per-title: the audio renditions (5 languages, full length - e.g.
8,772 s) and the subtitles (full-length WebVTT). Those are exposed by the master playlist
and by ``audio_tracks()`` / ``subtitles()`` here. Useless without video, but real.

CLI::

    python scripts/site_nfmirror.py search alpha
    python scripts/site_nfmirror.py rails
    python scripts/site_nfmirror.py resolve 81446288
    python scripts/site_nfmirror.py audio 83072510
    python scripts/site_nfmirror.py subs 83072510
"""

from __future__ import annotations

import argparse
import re
import sys

BASE = "https://tv.imgcdn.kim/newtv"
CDN_REFERER = "https://net89.cc/"
HOST_REFERER = "https://tv.imgcdn.kim/"
IMPERSONATE = "chrome"

MASTER_LINE = re.compile(r"^(?P<tag>#EXT-X-(?:MEDIA|STREAM-INF)):(?P<attrs>.*)$")
ATTR = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')
AUDIO = re.compile(r"#EXT-X-MEDIA:TYPE=AUDIO.*", re.I)
SUBS = re.compile(r"#EXT-X-MEDIA:TYPE=SUBTITLES.*", re.I)


def _session():
    from curl_cffi import requests as cr

    return cr.Session(impersonate=IMPERSONATE)


def _headers(for_cdn: bool = False) -> dict:
    return {
        "Referer": CDN_REFERER,
        "Origin": CDN_REFERER.rstrip("/"),
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
    }


def search(query: str, session=None) -> list[dict]:
    """The only working param name is ``s``; anything else silently returns Top Searches."""
    s = session or _session()
    r = s.get(f"{BASE}/search.php", params={"s": query}, headers=_headers(), timeout=30)
    r.raise_for_status()
    return [
        {"id": x["id"], "title": x.get("t", "")}
        for x in (r.json().get("searchResult") or [])
    ]


def rails(session=None) -> list[dict]:
    """Home feed. Bulk id lists - this is the enumerable catalogue."""
    s = session or _session()
    r = s.get(f"{BASE}/main.php", headers=_headers(), timeout=30)
    r.raise_for_status()
    j = r.json()
    out = []
    for post in j.get("post") or []:
        out.append(
            {
                "cate": post.get("cate", ""),
                "ids": [i for i in (post.get("ids") or "").split(",") if i],
            }
        )
    return out


def player(video_id: str, session=None) -> dict:
    s = session or _session()
    r = s.get(
        f"{BASE}/player.php", params={"id": str(video_id)}, headers=_headers(), timeout=30
    )
    r.raise_for_status()
    return r.json()


def master(video_id: str, session=None) -> str:
    """Fetch the master playlist text. Referer is mandatory: without it the CDN 404s."""
    s = session or _session()
    j = player(video_id, s)
    link = j.get("video_link")
    if not link:
        raise RuntimeError(f"no video_link for {video_id}: {j.get('error')!r}")
    r = s.get(link, headers=_headers(), timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"master playlist HTTP {r.status_code}")
    return r.text


def streams(video_id: str, session=None) -> dict:
    """Parse the master: variant ladder, audio renditions, subtitle renditions."""
    text = master(video_id, session)
    variants, audio, subs = [], [], []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF:"):
            a = dict(
                (k, v.strip('"')) for k, v in ATTR.findall(line.split(":", 1)[1])
            )
            uri = lines[i + 1].strip() if i + 1 < len(lines) else ""
            variants.append(
                {
                    "resolution": a.get("RESOLUTION"),
                    "bandwidth": a.get("BANDWIDTH"),
                    "uri": uri,
                }
            )
        elif line.startswith("#EXT-X-MEDIA:TYPE=AUDIO"):
            a = dict((k, v.strip('"')) for k, v in ATTR.findall(line.split(":", 1)[1]))
            audio.append({"language": a.get("LANGUAGE"), "name": a.get("NAME"), "uri": a.get("URI")})
        elif line.startswith("#EXT-X-MEDIA:TYPE=SUBTITLES"):
            a = dict((k, v.strip('"')) for k, v in ATTR.findall(line.split(":", 1)[1]))
            subs.append({"language": a.get("LANGUAGE"), "name": a.get("NAME"), "uri": a.get("URI")})
    return {"video_id": video_id, "variants": variants, "audio": audio, "subtitles": subs}


def _playlist_stats(url: str, session) -> dict:
    # the freecdn hosts are flaky and intermittently time out; never let that crash a CLI
    try:
        r = session.get(url, headers=_headers(for_cdn=True), timeout=30)
    except Exception as e:  # curl_cffi Timeout / ConnectionError
        return {"status": "transient-error", "error": type(e).__name__, "uri": url}
    if r.status_code != 200:
        return {"status": r.status_code, "uri": url}
    segs = [l.strip() for l in r.text.splitlines() if l.strip() and not l.startswith("#")]
    dur = [float(x) for x in re.findall(r"#EXTINF:([\d.]+)", r.text)]
    return {
        "status": 200,
        "segments": len(segs),
        "duration_s": round(sum(dur), 1),
        "endlist": "#EXT-X-ENDLIST" in r.text,
        "encrypted": "#EXT-X-KEY" in r.text,
        "first": segs[0] if segs else None,
        "uri": url,
    }


def audio_tracks(video_id: str, session=None) -> list[dict]:
    """Per-title, full-length AAC renditions (these are real)."""
    s = session or _session()
    out = []
    for a in streams(video_id, s)["audio"]:
        if not a["uri"] or ":///" in a["uri"]:
            out.append({**a, "status": "malformed-uri"})
            continue
        out.append({**a, **_playlist_stats(a["uri"], s)})
    return out


def subtitles(video_id: str, session=None) -> list[dict]:
    """Per-title full-length WebVTT (real)."""
    s = session or _session()
    out = []
    for sub in streams(video_id, s)["subtitles"]:
        uri = sub["uri"]
        if not uri:
            continue
        r = s.get(uri, headers=_headers(for_cdn=True), timeout=30)
        entry = {**sub, "status": r.status_code}
        if r.status_code == 200:
            vtt = re.search(r"^([^\n#]+\.vtt)$", r.text, re.M)
            if vtt:
                vu = uri.rsplit("/", 1)[0] + "/" + vtt.group(1)
                v = s.get(vu, headers=_headers(for_cdn=True), timeout=30)
                entry.update(
                    vtt_url=vu,
                    vtt_status=v.status_code,
                    vtt_bytes=len(v.content),
                    is_webvtt=v.content[:6] == b"WEBVTT",
                )
        out.append(entry)
    return out


def verify_segment(url: str, session=None, nbytes: int = 2 * 1024 * 1024) -> dict:
    """Fetch a segment head, check the 0x47/188-byte MPEG-TS cadence."""
    s = session or _session()
    r = s.get(
        url,
        headers={**_headers(for_cdn=True), "Range": f"bytes=0-{nbytes - 1}"},
        stream=True,
        timeout=60,
    )
    if r.status_code >= 400:
        r.close()
        raise RuntimeError(f"HTTP {r.status_code}")
    buf = b""
    for chunk in r.iter_content(262144):
        buf += chunk
        if len(buf) >= nbytes:
            break
    r.close()
    syncs = sum(1 for i in range(0, len(buf) - 187, 188) if buf[i] == 0x47)
    packets = len(buf) // 188
    return {
        "status": r.status_code,
        "bytes_read": len(buf),
        "magic": buf[:12].hex(),
        "ts_cadence": f"{syncs}/{packets}",
        "is_mpegts": buf[:1] == b"\x47" and packets and syncs == packets,
        "container": "mpegts",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["search", "rails", "resolve", "audio", "subs"])
    ap.add_argument("value", nargs="?", default="")
    a = ap.parse_args(argv)

    if a.command == "search":
        for hit in search(a.value):
            print(f"{hit['id']:>10s}  {hit['title']}")
        return 0

    if a.command == "rails":
        rs = rails()
        ids = set()
        for r in rs:
            print(f"{len(r['ids']):>3d} ids  {r['cate']}")
            ids |= set(r["ids"])
        print(f"\nrails={len(rs)} unique ids={len(ids)}")
        return 0

    if a.command == "resolve":
        st = streams(a.value)
        print(f"video_id {st['video_id']}")
        for v in st["variants"]:
            print(f"  {str(v['resolution']):>10s}  bw={v['bandwidth']}  {v['uri']}")
        for au in st["audio"]:
            print(f"  audio {au['language']} {au['name']}: {au['uri']}")
        for su in st["subtitles"]:
            print(f"  subs  {su['language']} {su['name']}: {su['uri']}")
        v = st["variants"][0] if st["variants"] else None
        if v:
            stats = _playlist_stats(v["uri"], _session())
            print(f"  -> {stats.get('segments')} segs, {stats.get('duration_s')}s, "
                  f"endlist={stats.get('endlist')}, encrypted={stats.get('encrypted')}")
        return 0

    if a.command == "audio":
        for t in audio_tracks(a.value):
            print(t)
        return 0

    if a.command == "subs":
        for t in subtitles(a.value):
            print(t)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
