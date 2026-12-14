"""Find the adapters, and hand a URL to the one that owns it.

The contract is deliberately small, because no two sources behave alike:

    NAME                     stable id, becomes ``Link.source``
    matches(url) -> bool     does this adapter own that URL?
    resolve(url) -> ResolveResult        required
    search(query) -> [Candidate]         optional
    availability() -> (bool, str)        optional: usable right now?
    LABEL, URL_HINTS                     optional, for listings only

How the URL is parsed, whether an API key is needed, whether an item is one file
or twelve, what a "quality" is called — all of that belongs to the adapter.
Anything shared here would have to be a lowest common denominator, and the
lowest common denominator is always wrong for at least one source.

To add a source you may fetch from, drop a module in ``sources/`` with NAME,
matches and resolve; the rest is discovered automatically.
"""

from __future__ import annotations

import importlib
import pkgutil

_PKG = "mediares.sources"
_cache = {}


def load(reload=False):
    """{name: module} for every adapter under sources/."""
    global _cache
    if _cache and not reload:
        return _cache

    found = {}
    pkg = importlib.import_module(_PKG)
    for info in pkgutil.iter_modules(pkg.__path__):
        mod = importlib.import_module(f"{_PKG}.{info.name}")
        name = getattr(mod, "NAME", None)
        if not name or not hasattr(mod, "resolve"):
            continue
        found[name] = mod
    _cache = found
    return found


def names():
    return sorted(load())


def get(name):
    return load().get(name)


def for_url(url):
    """Every adapter claiming the URL; the caller takes the first that resolves."""
    return [m for _, m in sorted(load().items()) if _safe_matches(m, url)]


def resolve(url, source=None, timeout=20):
    """Resolve with one adapter, or with the first that claims the URL."""
    if source:
        mod = get(source)
        if mod is None:
            raise KeyError(f"no such source: {source} (try: {', '.join(names())})")
        return mod.resolve(url, timeout=timeout)

    claimed = for_url(url)
    if not claimed:
        raise LookupError(f"no adapter claims {url} (try: {', '.join(names())})")

    last = None
    for mod in claimed:
        try:
            result = mod.resolve(url, timeout=timeout)
        except Exception as exc:  # an adapter's own failure must not hide the next
            last = exc
            continue
        if result.links:
            return result
        last = result
    if isinstance(last, Exception):
        raise last
    return last


def search(query, source=None, limit=10):
    """{[source]: [Candidate]} for every adapter that can search."""
    out = {}
    mods = [get(source)] if source else [m for _, m in sorted(load().items())]
    for mod in mods:
        if mod is None or not hasattr(mod, "search"):
            continue
        ok, _ = _safe_available(mod)
        if not ok:
            continue
        try:
            found = mod.search(query, limit=limit) or []
        except Exception:
            continue
        if found:
            out[mod.NAME] = found
    return out


def _safe_matches(mod, url):
    try:
        return bool(mod.matches(url))
    except Exception:
        return False


def _safe_available(mod):
    if not hasattr(mod, "availability"):
        return True, ""
    try:
        return mod.availability()
    except Exception as exc:
        return False, str(exc)
