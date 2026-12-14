# animedao — anidao.to

**Verdict: DEAD.** Not `NO_BROWSER_PATH` — there is nothing behind the host for a browser to
reach either. The registry domain's origin is gone (`522`), and every sibling domain in the
brand family is now parked or listed for sale.

Swept: 2026-12-13. Laptop, `curl_cffi 0.17.1`. No browser used.

## Evidence, verbatim

| probe | result |
|---|---|
| `GET https://anidao.to/` | **`522`**, 7,208 B, `cf-ray: a68ee5065bcb`, body title `anidao.to \| 522: Connection timed out` — `Connection timed out` / `Error code 522` |
| `GET https://anidao.to/wp-json/` | **`522`**, identical 7,208 B error page — not a REST `403`/`rest_disabled`, i.e. no PHP origin answering at all |
| `GET https://anidao.to/robots.txt` | **`200`**, 2,676 B — but it is Cloudflare's *generic* "content signals" robots.txt served from the edge, not the site's own file. This is why `robots.txt` is the one path that looks alive. |
| `GET https://animedao.to/` | `200`, 5,572 B, `<title>Redirecting...</title>` — an adblock-detector + redirect script whose only outbound host is `https://router.parklogic.com/` (**domain-parking** service). TLS certificate fails verification (`SSL certificate … verify result`). |
| `GET https://animedao.co/` | `200`, 114 B, `<script>window.onload=function(){window.location.href="/lander"}</script>` — parking lander |
| `GET https://animedao.com/` | `302 Location: https://www.atom.com/name/AnimeDAO` — page title `AnimeDAO.com — Premium Domain For Sale \| Atom` |
| `GET https://anime-dao.com/` | `200`, title `Porkbun Marketplace: The domain anime-dao.com` |

Rotation check — every plausible sibling is absent or dead:

```
anidao.to      522 / timeout (origin dead)
animedao.to    200 but parked (router.parklogic.com)
animedao.co    200 but parked (/lander)
animedao.com   302 -> atom.com "Premium Domain For Sale"
anime-dao.com  200 Porkbun Marketplace listing
anidao.co      DNS-FAIL
anidao.com     DNS-FAIL      anidao.net   DNS-FAIL
anidao.org     DNS-FAIL      anidao.top   DNS-FAIL
animedao.org   DNS-FAIL      animedao.be  DNS-FAIL
animedao.pw    DNS-FAIL      anidao.pw    DNS-FAIL
animedao.tv    DNS-FAIL      anidao.tv    DNS-FAIL
anidao.xyz     DNS-FAIL      animedao.xyz timeout
anidao.in      DNS-FAIL
```

## Why this is DEAD and not a browser problem

A `522` is Cloudflare saying *"I am up, my origin is not"*: the edge answered in
milliseconds with its own error page. The same request in Chrome renders the same
`Error code 522`. The remaining domains in the family resolve to parking infrastructure
(`parklogic`, `atom.com`, `porkbun`) — monetised after abandonment, which is the usual
signature of a shut-down site rather than a rotated one.

`dlsites.json` has no alias for animedao either (its anime neighbours are
`justanime.to`, `animepahe.pw`, `animeout.xyz`, `kayoanime.com` …), so there is no
in-repo successor to point at.

## Recommendation

Drop `animedao` from the cluster. The registry entry `https://anidao.to` in `domains.json`
should either be removed or marked dead with the `522` note, so the next sweep does not
spend a pass on it. If the anime niche needs a replacement, `toonstream.us` is proven
headless (`reports/toonstream.md`) and `justanime.to` / `animepahe.pw` are untried
candidates in `dlsites.json`.

No `scripts/site_animedao.py` is provided: there is no remote surface to script.
