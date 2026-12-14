#!/usr/bin/env python3
"""
merge_sweep.py - collect one out.json per site into a single blocker report.

Input: a directory of `sweep-<domain>/out.json` (the artifacts of the deep-sweep
matrix run). Output: a markdown report grouped by how far each site got, with the
exact blocker string from the JSON for every site that produced nothing.

Nothing here interprets a site's quality; it reports the ladder's own verdict, so
"blocked" always comes with the reason the ladder recorded.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys
from collections import Counter
from urllib.parse import urlparse

AD_HOSTS = ("2mdn.net", "doubleclick", "googlevideo", "google-analytics", "googletagmanager",
            "gstatic", "vidverto", "adservice", "adsystem", "imasdk", "amazon-adsystem",
            "adnxs", "criteo", "taboola", "outbrain", "popads", "propellerads", "hilltopads")
ASSET_RE = re.compile(r"\.(png|jpe?g|gif|svg|webp|ico|css|js|woff2?)($|\?)", re.I)


def is_noise(u: str) -> bool:
    ul = (u or "").lower()
    return (any(h in ul for h in AD_HOSTS) or bool(ASSET_RE.search(ul))
            or "/collect?v=" in ul or "/pagead/" in ul)


def same_site(url: str, site: str) -> bool:
    """A link on the site's own domain is a page, never a download host.

    movieparadise.org/attention-all-1fichier-users/ matched "1fichier" and read as a
    free-host hit; it is a blog post about 1fichier.
    """
    h, s = host_of(url), (site or "").lower().removeprefix("www.")
    if not h or not s:
        return False
    return h == s or h.endswith("." + s)


def clean(rec: dict) -> dict:
    """Drop ad/analytics/image URLs that a naive capture mistakes for a hit.

    A 1 MiB Google ad passes a Range magic check exactly like a real mp4, and an
    analytics beacon passes any substring test, so filtering has to happen by host.
    """
    dom = rec.get("domain") or ""
    for key in ("hubs", "files", "hosts"):
        rec[key] = [u for u in (rec.get(key) or [])
                    if not is_noise(u) and not same_site(u, dom)]
    v = rec.get("verify") or {}
    if v and (is_noise(v.get("url") or "") or same_site(v.get("url") or "",
                                                          rec.get("domain") or "")):
        rec["verify"] = None
        rec["verdict"] = rec.get("verdict") if rec.get("verdict") != "DIRECT FILE" else "hub reached"
    return rec


VERDICT_ORDER = {
    "DIRECT FILE": 0,
    "file url seen (unverified)": 1,
    "hub reached": 2,
    "free host seen": 3,
    "buttons only": 4,
    "movie page only": 5,
    "cf_challenge": 6,
    "blocked": 7,
}


def host_of(url: str) -> str:
    try:
        return urlparse(url).netloc.lower().removeprefix("www.")
    except Exception:
        return ""


def load(root: pathlib.Path) -> list[dict]:
    out = []
    for f in sorted(root.rglob("out.json")):
        try:
            rec = json.loads(f.read_text())
        except Exception as exc:
            out.append({"domain": f.parent.name.replace("sweep-", ""), "verdict": "UNREADABLE",
                        "blocker": f"json_error: {exc}", "hubs": [], "files": [],
                        "hosts": [], "elapsed_s": None, "ladder": {}})
            continue
        if isinstance(rec, list):
            rec = rec[0]
        out.append(clean(rec))
    return out


def group_of(r: dict) -> str:
    if r["hubs"] or r["files"] or r["hosts"]:
        return "captured a hub or file host"
    if r.get("movie_page"):
        return "reached the movie page, no link"
    return "blocked before the movie page"


def main() -> None:
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "artifacts")
    outp = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else "reports/deep-sweep.md")
    recs = load(root)
    if not recs:
        sys.exit(f"no out.json under {root}")
    recs.sort(key=lambda r: (VERDICT_ORDER.get(r.get("verdict"), 9), r["domain"]))

    groups: dict[str, list[dict]] = {}
    for r in recs:
        groups.setdefault(group_of(r), []).append(r)

    blockers = Counter(r.get("blocker") or "none" for r in recs)
    total = len(recs)
    hit = groups.get("captured a hub or file host", [])
    hub_hosts = Counter()
    for r in hit:
        for u in (r["hubs"] + r["files"] + r["hosts"]):
            h = host_of(u)
            if h:
                hub_hosts[h] += 1

    lines = [f"# Deep sweep: {total} sites, one runner each", ""]
    lines.append(f"*{len(hit)} sites produced a hub or file URL, "
                 f"{len(groups.get('reached the movie page, no link', []))} reached the movie page "
                 f"but no link, {len(groups.get('blocked before the movie page', []))} never got that far.*")
    lines += ["", "Each job ran `scripts/deep_sweep.py --domain <d>` on its own runner; the ladder is "
              "l0 http → l1 search → l2 movie page → l3 anchor labels → l4 real browser with request "
              "capture → l6 Range-verify. `blocker` is the string the script itself recorded.", ""]

    if hub_hosts:
        lines += ["## Hosts that were actually reached", "", "| host | sites |", "|---|---|"]
        lines += [f"| `{h}` | {n} |" for h, n in hub_hosts.most_common()]
        lines.append("")

    for title in ("captured a hub or file host", "reached the movie page, no link",
                  "blocked before the movie page"):
        rows = groups.get(title, [])
        lines += [f"## {title} ({len(rows)})", ""]
        if not rows:
            lines += ["_none_", ""]
            continue
        lines += ["| site | verdict | blocker | hubs | files | secs | first hub | why it stopped |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            first = host_of(r["hubs"][0]) if r.get("hubs") else "-"
            ladder = r.get("ladder") or {}
            last = list(ladder.items())[-1] if ladder else ("-", {})
            why = f"{last[0]}: {str(last[1].get('detail', ''))[:110]}"
            lines.append(f"| {r['domain']} | {r.get('verdict')} | `{r.get('blocker') or '-'}` | "
                         f"{len(r.get('hubs') or [])} | {len(r.get('files') or [])} | "
                         f"{r.get('elapsed_s')} | {first} | {why} |")
        lines.append("")

    lines += ["## Blocker histogram", "", "| blocker | sites |", "|---|---|"]
    lines += [f"| `{b}` | {n} |" for b, n in blockers.most_common()]
    lines.append("")
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text("\n".join(lines) + "\n")
    print(f"wrote {outp}: {total} sites, {len(hit)} with a hub/file host")
    for h, n in hub_hosts.most_common(8):
        print(f"   {h}: {n}")


if __name__ == "__main__":
    main()
