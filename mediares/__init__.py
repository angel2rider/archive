"""mediares — a source-per-plugin resolver for media you are allowed to fetch.

Every source is a module of its own under ``sources/``: there is no shared
scraping template, because no two sources end on a file the same way. The
framework here only does the three things that really are common:

  * discovery          (``registry``)
  * believing a link   (``verify``: a link is bytes, not a page)
  * saving the bytes   (``download``)

Adapters shipped: ``archive_org``, ``jellyfin``, ``direct``.
"""

from .models import Candidate, Link, ResolveResult, human_size
from . import registry, verify, download

__all__ = [
    "Candidate", "Link", "ResolveResult", "human_size",
    "registry", "verify", "download",
]
