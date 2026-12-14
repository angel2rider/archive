#!/usr/bin/env python3
"""
mediares — resolve and download media from sources you are allowed to fetch.

Every source is its own adapter under mediares/sources/ (see mediares/registry.py
for the contract): Internet Archive, your own Jellyfin server, and plain file
URLs on hosts you control. There is no shared scraping step, because no two
sources end on a file the same way.

    python3 -m mediares.cli sources
    python3 -m mediares.cli search "night of the living dead"
    python3 -m mediares.cli search "night of the living dead" --source archive_org
    python3 -m mediares.cli resolve https://archive.org/details/night_of_the_living_dead
    python3 -m mediares.cli resolve https://archive.org/details/<id> --json
    python3 -m mediares.cli resolve https://archive.org/details/<id> --verify
    python3 -m mediares.cli download https://archive.org/details/<id> --label 512kb
    python3 -m mediares.cli download https://media.example/movie.mp4 -o ./downloads
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# running this file directly puts mediares/ (not the repo root) on sys.path,
# so add the parent before importing the package itself
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mediares import download as dl
from mediares import registry, verify
from mediares.models import human_size


def cmd_sources(args):
    adapters = registry.load()
    if not adapters:
        print("no adapters found")
        return 1
    for name in sorted(adapters):
        mod = adapters[name]
        label = getattr(mod, "LABEL", "")
        ok, why = (mod.availability() if hasattr(mod, "availability") else (True, ""))
        state = "ready" if ok else f"unavailable — {why}"
        caps = ["resolve"]
        if hasattr(mod, "search"):
            caps.append("search")
        print(f"{name:14} {label}")
        print(f"{'':14} {state}; {', '.join(caps)}")
    return 0


def cmd_search(args):
    found = registry.search(args.query, source=args.source, limit=args.limit)
    if not found:
        print("nothing found")
        return 1
    if args.json:
        print(json.dumps({s: [c.as_dict() for c in cs] for s, cs in found.items()},
                         indent=2))
        return 0
    for source, candidates in found.items():
        print(f"\n{source}")
        for c in candidates:
            year = f" ({c.year})" if c.year else ""
            print(f"  {c.title}{year}\n    {c.url}")
    return 0


def _resolve(args):
    return registry.resolve(args.url, source=args.source, timeout=args.timeout)


def cmd_resolve(args):
    try:
        result = _resolve(args)
    except (KeyError, LookupError) as exc:
        print(f"{exc}", file=sys.stderr)
        return 2

    if args.verify:
        for link in result.links:
            p = verify.probe(link.url, headers=link.headers, timeout=args.timeout)
            link.verified = p.ok
            if p.ok:
                link.mime = link.mime or p.mime
                link.size_bytes = link.size_bytes or p.size
                link.url = p.final_url or link.url
            else:
                link.note = (link.note + "; " if link.note else "") + p.reason

    if args.json:
        print(json.dumps(result.as_dict(), indent=2))
        return 0 if result.links else 1

    print(f"{result.title or result.url}")
    for note in result.notes:
        print(f"  note: {note}")
    for i, link in enumerate(result.links):
        mark = "ok " if link.verified else "   "
        expired = " [expired]" if link.expired else ""
        print(f"[{i}] {mark}{link.label}  {human_size(link.size_bytes)}"
              f"  {link.server}{expired}")
        print(f"     {link.url}")
        if link.note:
            print(f"     {link.note}")
    return 0 if result.links else 1


def cmd_download(args):
    try:
        result = _resolve(args)
    except (KeyError, LookupError) as exc:
        print(f"{exc}", file=sys.stderr)
        return 2
    if not result.links:
        print("nothing to download", file=sys.stderr)
        return 1

    if args.index is not None:
        if not 0 <= args.index < len(result.links):
            print(f"no link {args.index} (0..{len(result.links) - 1})", file=sys.stderr)
            return 2
        link = result.links[args.index]
    elif args.label:
        wanted = args.label.lower()
        matches = [l for l in result.links if wanted in l.label.lower()]
        if not matches:
            print(f"no link matching {args.label!r}", file=sys.stderr)
            return 2
        link = max(matches, key=lambda l: l.size_bytes or 0)
    else:
        link = result.best()
        if link is None:
            print("every link is expired; resolve again", file=sys.stderr)
            return 1

    p = verify.probe(link.url, headers=link.headers, timeout=args.timeout)
    if not p.ok:
        print(f"refusing a link the server would not serve: {p.reason}", file=sys.stderr)
        return 1

    print(f"{result.title or ''} — {link.label}  {human_size(p.size)}")
    ok, where = dl.fetch(link, out_dir=args.output, jobs=args.jobs, verbose=args.verbose)
    print(where if ok else f"failed: {where}", file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def build_parser():
    p = argparse.ArgumentParser(
        prog="mediares/cli.py",
        description="resolve and download media from sources you are allowed to fetch",
    )
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("sources", help="list the adapters and whether they are usable")
    s.set_defaults(func=cmd_sources)

    def common(sp):
        sp.add_argument("--source", help="use one adapter by name (see: sources)")
        sp.add_argument("--timeout", type=int, default=20)
        sp.add_argument("--json", action="store_true", help="machine-readable output")

    s = sub.add_parser("search", help="search a source (only adapters that can)")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=10)
    common(s)
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("resolve", help="turn a page/API URL into direct file links")
    s.add_argument("url")
    s.add_argument("--verify", action="store_true",
                   help="ask each link's server for one byte before offering it")
    common(s)
    s.set_defaults(func=cmd_resolve)

    s = sub.add_parser("download", help="resolve, then save the best (or chosen) link")
    s.add_argument("url")
    s.add_argument("-o", "--output", default="./downloads")
    s.add_argument("--index", type=int, help="pick by position (see resolve)")
    s.add_argument("--label", help="pick by substring of the label")
    s.add_argument("-j", "--jobs", type=int, default=16)
    s.add_argument("-v", "--verbose", action="store_true")
    common(s)
    s.set_defaults(func=cmd_download)

    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
