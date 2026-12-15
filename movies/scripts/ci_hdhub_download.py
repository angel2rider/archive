#!/usr/bin/env python3
"""ci_hdhub_download.py - end-to-end HDHub4u proof on a runner.

  title -> live domain -> movie page -> hubcloud/gamerxyt -> signed R2 URL
        -> aria2c (max connections/splits, every mirror of the file)
        -> verify: size == server total, Matroska, runtime, decode samples

Run from movies/ (imports hdhub_agent / hdhub4u_bypass from there)::

    python3 scripts/ci_hdhub_download.py "Fighter 2024" -q 1080p --max-gb 8

Exit 0 only when the downloaded file is the complete, playable movie.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from hdhub_agent import HDHubAgent                       # noqa: E402
from hdhub4u_bypass import (                             # noqa: E402
    UA, filename_from_response, parse_size_label, pick_best, quality_res,
)

MIN_MATCH_SCORE = 0.5


def res_rank(label):
    try:
        return int(quality_res(label) or 0)
    except (TypeError, ValueError):
        return 0


def http_total(url):
    """Authoritative byte size from a 1-byte ranged GET (never reads the body)."""
    try:
        import curl_cffi.requests as http
        r = http.get(url, headers={"Range": "bytes=0-0"},
                     impersonate="chrome", timeout=60, stream=True)
    except Exception as e:                                # noqa: BLE001
        return None, f"range probe failed: {e}"
    try:
        cr = r.headers.get("content-range") or ""
        m = re.match(r"bytes\s+\d+-\d+/(\d+)", cr)
        if r.status_code == 206 and m:
            return int(m.group(1)), "206 content-range"
        cl = r.headers.get("content-length")
        ctype = (r.headers.get("content-type") or "").lower()
        if (r.status_code == 200 and cl and int(cl) > 0
                and "text/html" not in ctype):
            return int(cl), "200 content-length (server ignored Range)"
        return None, f"HTTP {r.status_code} {ctype or '?'}, no usable size header"
    finally:
        r.close()


def probe_links(links, max_probe=4):
    """Probe links (best first); return every one with a plausible file size.

    HubCloud renders dead-token placeholders (pixeldrain /u/, tiny HTML
    pages) next to real signed URLs, so the label alone is not proof. All
    good ones are kept because a host can pass the probe and still refuse
    the real download (workers.dev tokens expire within minutes).
    """
    best = pick_best(links)
    ordered = ([best] if best else []) + [l for l in links if l is not best]
    good, seen = [], set()
    for link in ordered[:max_probe]:
        url = link["url"]
        if url in seen or "pixeldrain.dev/u/" in url:   # expired-token decoy
            continue
        seen.add(url)
        total, note = http_total(url)
        if total and total >= 50 * 1024 ** 2:
            good.append({"link": link, "total": total, "note": note})
    return good


def choose(agent, query, quality, max_bytes):
    """Search, then resolve pages until one yields downloadable qualities."""
    matches, imdb, domain = agent.find_movie(query)
    info = {"query": query, "imdb": imdb, "domain": domain,
            "matches": matches[:5], "tried": []}
    if not matches:
        return None, info
    for cand in matches[:3]:
        if cand["score"] < MIN_MATCH_SCORE:
            break
        res = agent.resolve_page(cand["url"], quality)
        quals = [q for q in res.get("qualities", []) if q.get("links")]
        info["tried"].append({"page": cand["url"], "score": cand["score"],
                              "qualities_with_links": len(quals)})
        if not quals:
            continue
        within = [q for q in quals if not q.get("size_bytes")
                  or q["size_bytes"] <= max_bytes]
        if not within:
            info["error"] = (f"all {len(quals)} qualities exceed the "
                             f"{max_bytes / 1024**3:.1f} GiB cap")
            return None, info
        within.sort(key=lambda q: (res_rank(q["label"]),
                                   bool(q.get("best"))), reverse=True)
        return {"page": cand["url"], "match": cand, "resolved": res,
                "qualities": within}, info
    info.setdefault("error", "no candidate page produced download links")
    return None, info


def aria2(url, mirrors, outdir, filename, referer, conns, split,
         single_stream=False):
    os.makedirs(outdir, exist_ok=True)
    if single_stream:
        # the host ignores Range: parallel requests only earn 429s
        conns, split = 1, 1
    cmd = ["aria2c",
           "-x", str(conns), "--max-connection-per-server=16",
           "-s", str(split), "-k", "1M", "--min-split-size=1M",
           "--continue=true", "--auto-file-renaming=false",
           "--file-allocation=none", "--max-tries=10", "--retry-wait=5",
           "--connect-timeout=15", "--timeout=60", "--summary-interval=15",
           "--user-agent=" + UA,
           "-d", outdir, "-o", filename,
           "--referer=" + (referer or url), url]
    cmd.extend(u for u in mirrors if u != url)
    t0 = time.time()
    rc = subprocess.call(cmd)
    return rc, time.time() - t0


def summary_md(rep):
    lines = [f"## HDHub4u CI: {rep.get('query')}", "",
             f"- ok: **{rep.get('ok')}**",
             f"- page: {rep.get('page')}",
             f"- quality: {rep.get('quality_label')} ({rep.get('quality_server')}, via {rep.get('resolved_via')})",
             f"- size: {rep.get('size_label_human')} label, {rep.get('server_total_human')} server",
             f"- downloaded: {rep.get('downloaded_human')} in {rep.get('seconds', 0):.0f}s"
             f" ({rep.get('speed_mib_s', 0):.1f} MiB/s)",
             f"- verified: {rep.get('verified')}",
             f"- sha256: {rep.get('sha256')}"]
    for e in rep.get("errors", []):
        lines.append(f"- **error**: {e}")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("-q", "--quality", default="1080p")
    ap.add_argument("--max-gb", type=float, default=8.0)
    ap.add_argument("--min-minutes", type=float, default=40.0)
    ap.add_argument("--conns", type=int, default=16)
    ap.add_argument("--split", type=int, default=32)
    ap.add_argument("--output", default="downloads")
    ap.add_argument("--json")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    max_bytes = int(a.max_gb * 1024 ** 3)
    rep = {"query": a.query, "quality": a.quality, "ok": False,
           "errors": [], "started": int(time.time())}
    if shutil.which("aria2c") is None:
        rep["errors"].append("aria2c not installed")
    agent = HDHubAgent()

    chosen, info = choose(agent, a.query, a.quality, max_bytes)
    rep.update(info)
    if not chosen:
        rep["errors"].append(info.get("error", "nothing resolved"))
        return finish(rep, a)

    # a quality can carry only dead mirrors (HTML interstitials, expired
    # tokens), so probe every resolved quality before declaring the movie dead
    q, good = None, []
    for cand_q in chosen["qualities"][:4]:
        good = probe_links(cand_q["links"])
        if good:
            q = cand_q
            break
    if not q:
        rep["errors"].append("no link answered with a real file size")
        return finish(rep, a)

    rep.update(page=chosen["page"], match=chosen["match"]["title"],
               match_score=chosen["match"]["score"],
               quality_label=q["label"], quality_server=q["server"],
               resolved_via=q.get("resolved_via"),
               size_label=parse_size_label(q["label"]),
               links=len(q["links"]), probed_good=len(good),
               server_total=good[0]["total"],
               server_total_note=good[0]["note"])

    total = good[0]["total"]
    if total > max_bytes:
        rep["errors"].append(f"file is {total / 1024**3:.1f} GiB, over the "
                             f"{a.max_gb:.1f} GiB cap")
        return finish(rep, a)
    label = parse_size_label(q["label"])
    if label:
        diff = abs(total - label) / total
        rep["label_diff"] = round(diff, 3)
        if diff > 0.10:
            rep["errors"].append(f"page label {label} differs {diff:.0%} from "
                                 f"server total {total} - wrong file?")
            return finish(rep, a)

    if a.dry_run:
        best = good[0]["link"]
        rep.update(file=os.path.join(a.output,
                                     filename_from_response(best["url"])),
                   filename=filename_from_response(best["url"]),
                   mirrors=len(agent.mirror_urls(q["links"], best["url"])),
                   ok=True)
        return finish(rep, a)

    # try up to three probed-good links: a token can die between probe and GET
    attempts, done = [], None
    for g in good[:3]:
        link, total, note = g["link"], g["total"], g["note"]
        filename = filename_from_response(link["url"])
        path = os.path.join(a.output, filename)
        for leftover in (path, path + ".aria2"):
            if os.path.exists(leftover):
                os.remove(leftover)
        mirrors = agent.mirror_urls(q["links"], link["url"])
        rc, secs = aria2(link["url"], mirrors, a.output, filename,
                         chosen["page"], a.conns, a.split,
                         single_stream="ignored Range" in (note or ""))
        size = os.path.getsize(path) if os.path.exists(path) else 0
        att = {"name": link["name"], "url": link["url"][:90], "aria2_rc": rc,
               "size": size, "expected": total,
               "speed_mib_s": round(size / 1024 ** 2 / secs, 1) if secs and size else 0}
        attempts.append(att)
        if rc == 0 and size == total:
            done = dict(att, path=path, filename=filename, seconds=round(secs, 1))
            break
        if os.path.exists(path):
            os.remove(path)
    rep["attempts"] = attempts
    if not done:
        last = attempts[-1]
        rep.update(aria2_rc=last["aria2_rc"], downloaded=last["size"],
                   speed_mib_s=last["speed_mib_s"], server_total=last["expected"])
        rep["errors"].append(f"aria2c failed on all {len(attempts)} link(s) "
                             f"(last rc {last['aria2_rc']}, {last['size']} of "
                             f"{last['expected']} bytes)")
        return finish(rep, a)

    rep.update(file=done["path"], filename=done["filename"],
               aria2_rc=0, seconds=done["seconds"],
               downloaded=done["size"], speed_mib_s=done["speed_mib_s"],
               server_total=done["expected"], mirrors=len(mirrors))
    path = done["path"]
    total = done["expected"]

    vjson = os.path.join(a.output, ".verify.json")
    vr = subprocess.call([sys.executable, os.path.join(HERE, "verify_movie.py"),
                          path, "--expected-size", str(total),
                          "--min-minutes", str(a.min_minutes),
                          "--json", vjson])
    try:
        v = json.load(open(vjson))
    except Exception:                                    # noqa: BLE001
        v = {}
    rep.update(verified=bool(v.get("verified")), duration_hms=v.get("duration_hms"),
               sha256=v.get("sha256"), video_codec=v.get("video_codec"),
               width=v.get("width"), height=v.get("height"))
    if vr != 0:
        rep["errors"].append("verify_movie.py failed")

    if not a.keep:
        os.remove(path)
        rep["deleted"] = True
    rep["ok"] = not rep["errors"]
    return finish(rep, a)


def finish(rep, a):
    rep["finished"] = int(time.time())
    rep["size_label_human"] = human(rep.get("size_label") or 0)
    rep["server_total_human"] = human(rep.get("server_total") or 0)
    rep["downloaded_human"] = human(rep.get("downloaded") or 0)
    if a.dry_run:
        rep["ok"] = not rep["errors"]
    if a.json:
        with open(a.json, "w") as f:
            json.dump(rep, f, indent=2)
    print(json.dumps({k: v for k, v in rep.items() if k != "matches"},
                     indent=2, ensure_ascii=False))
    md = summary_md(rep)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(md)
    return 0 if rep["ok"] else 1


def human(n):
    n = float(n)
    for u in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or u == "TiB":
            return f"{n:.1f} {u}"
        n /= 1024.0


if __name__ == "__main__":
    sys.exit(main())
