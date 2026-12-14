# topmovies - DEAD

**Verdict: `DEAD`** - the domain no longer exists in the `.club` registry. This is not a
rotation to guess around; it is a dropped domain. Verified 2026-12-13.

## Evidence

### 1. Authoritative NXDOMAIN (from the `.club` TLD itself)

DNS-over-HTTPS against Cloudflare returns **Status 3 = NXDOMAIN**, with the authority
section showing the *TLD's* SOA - i.e. the name is not registered at all:

```
GET https://cloudflare-dns.com/dns-query?name=moviesleech.club&type=A
{"Status":3,...,"Authority":[{"name":"club","type":6,
  "data":"ns1.dns.nic.club. admin.tldns.godaddy. 1797100616 ..."}]}

GET https://cloudflare-dns.com/dns-query?name=moviesleech.club&type=NS
{"Status":3,...,"Authority":[{"name":"club","type":6,
  "data":"ns1.dns.nic.club. admin.tldns.godaddy. 1797100755 ..."}]}
```

Note the absent NS answer: a *parked* or *lapsed-but-registered* domain would still
return NS records. No NS + NXDOMAIN at the TLD = **dropped from the registry**.

`dig +short moviesleech.club A @1.1.1.1` returns nothing. `www.moviesleech.club` and
`topmovies.club` return `gaierror` / `curl: (6) Could not resolve host`.

### 2. The adjacent TLD is a for-sale parking page

`https://moviesleech.com` resolves (52.40.42.113) but is not the site:

```
200 ... <title>moviesleech.com for sale | Spaceship.com</title>
     "moviesleech.com is for..."   (parked/for-sale landing page)
```

So the brand's `.com` is being sold and its `.club` was dropped - the operator has
abandoned both names we can find.

### 3. No successor found

Probed and all NXDOMAIN (`curl` code `000`):
`moviesleech.{club,net,top,site,shop,cyou,rest,cv}`.

The upstream registry this repo's `domains.json` is generated from
(`SaurabhKaperwan/Utils/refs/heads/main/urls.json`, 25 entries, read today) **still lists
`topmovies -> https://moviesleech.club`** - so the upstream is stale on this entry too.
There is no fresher domain to copy across.

## Consequence

No chain can be built: every approach in the brief (search API, sitemap, `?s=`, JSON API)
requires at least one resolvable hostname. There is nothing to probe, so there is no
blocker string beyond the DNS failure itself:

```
curl: (6) Could not resolve host: moviesleech.club. Domain name not found.
DoH type=A  -> {"Status":3}   (NXDOMAIN, authority = club TLD SOA)
```

## Recommendation

Remove `topmovies` from `domains.json` rather than leaving a dead entry, or mark it
`DEAD` so future sweeps skip it. Note for whoever regenerates the registry: the upstream
`urls.json` is itself stale here, so regenerating will reintroduce this dead domain.

No `scripts/site_topmovies.py` was written - there is no host to talk to.
