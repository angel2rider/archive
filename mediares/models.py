"""Value types every adapter fills in.

Nothing here knows how any particular source works. An adapter decides what a
"quality" means for its own site (a label, a file name, a stream profile) and
puts it in ``label``; the rest of the tool never interprets it.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field


def human_size(n):
    """12884901888 -> '12.0 GB'."""
    if not n:
        return "?"
    units = ["B", "KB", "MB", "GB", "TB"]
    f = float(n)
    i = 0
    while f >= 1024 and i < len(units) - 1:
        f /= 1024.0
        i += 1
    return f"{int(f)} B" if i == 0 else f"{f:.1f} {units[i]}"


@dataclass
class Candidate:
    """One thing a search found. Adapters put site-specific ids in ``cid``."""

    source: str
    title: str
    url: str
    year: int | None = None
    cid: str = ""
    extra: dict = field(default_factory=dict)

    def as_dict(self):
        return asdict(self)


@dataclass
class Link:
    """One URL that should be bytes.

    ``verified`` means :mod:`mediares.verify` asked the server for a byte and
    got one. ``expires_at`` is set only by adapters that know a signature's
    lifetime (signed object storage does; a plain file server does not).
    """

    source: str
    url: str
    label: str = "file"
    server: str = ""
    size_bytes: int | None = None
    mime: str = ""
    headers: dict = field(default_factory=dict)
    expires_at: float | None = None
    verified: bool = False
    note: str = ""

    @property
    def expired(self):
        return self.expires_at is not None and time.time() > self.expires_at

    def as_dict(self):
        d = asdict(self)
        d["size"] = human_size(self.size_bytes)
        d["expired"] = self.expired
        return d


@dataclass
class ResolveResult:
    source: str
    url: str
    title: str = ""
    links: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def best(self):
        usable = [l for l in self.links if not l.expired]
        if not usable:
            return None
        return max(usable, key=lambda l: (l.verified, l.size_bytes or 0))

    def as_dict(self):
        return {
            "source": self.source,
            "url": self.url,
            "title": self.title,
            "notes": self.notes,
            "links": [l.as_dict() for l in self.links],
        }
