#!/usr/bin/env python3
"""Probe candidate enumerators and print verbatim status + body excerpt.

Not a crawler: this only decides which endpoint actually enumerates, so
scripts/index_sources.py gets a source only where there is real evidence.
"""
from __future__ import annotations
import json, sys, time
from curl_cffi import requests as http

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/158.0.0.0 Safari/537.36")


def s():
    x = http.Session(impersonate="chrome")
    x.headers.update({"User-Agent": UA})
    return x


def show(label, url, sess=None, **kw):
    sess = sess or s()
    t0 = time.time()
    try:
        r = sess.get(url, timeout=kw.pop("timeout", 40), **kw)
    except Exception as e:
        print(f"[{label}] EXC {type(e).__name__}: {e}  ({time.time()-t0:.1f}s)")
        return None
    body = r.text if r.content else ""
    print(f"[{label}] {r.status_code} {len(r.content)}B {time.time()-t0:.1f}s "
          f"ct={r.headers.get('content-type','')!r}")
    print("   body: " + body[:400].replace("\n", " ⏎ "))
    return r


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "hd"):
        h = s()
        h.headers.update({"x-typesense-api-key": "xyz",
                          "Referer": "https://new18.hdhub4u.cl/",
                          "Origin": "https://new18.hdhub4u.cl"})
        for pg in (1, 2):
            show(f"typesense p{pg}",
                 f"https://search.pingora.fyi/collections/post/documents/search"
                 f"?q=*&query_by=post_title&per_page=250&page={pg}", h)
    if which in ("all", "skym"):
        show("skymovies sitemap", "https://new6.skymovieshd.clinic/sitemap.xml")
    if which in ("all", "mod"):
        show("moviesmod sitemap", "https://moviesmod.free/sitemap.xml")
    if which in ("all", "toon"):
        show("toon q=a", "https://toonstream.us/search/all?q=a")
        show("toon q=*", "https://toonstream.us/search/all?q=*")
        show("toon sitemap", "https://toonstream.us/sitemap.xml")
    if which in ("all", "rtally"):
        show("rtally sitemap", "https://rtally.site/sitemap.xml")
    if which in ("all", "wp"):
        for name, base in (("hindmoviez", "https://v5.hindmovie.im"),
                           ("rogmovies", "https://rogmovies.beauty"),
                           ("bollyflix", "https://new1.bollyflix.tours"),
                           ("dudefilms", "https://dudefilms.tours"),
                           ("mlsbd", "https://mlsbd.co"),
                           ("moviesdrive", "https://new6.moviesdrive.cyou"),
                           ("fibwatch", "https://fibwatch.art")):
            for p in ("/sitemap.xml", "/wp-sitemap.xml", "/sitemap_index.xml"):
                show(f"{name}{p}", base + p)
