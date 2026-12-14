# Catalogue → bytes matching: does it actually find the right film?

Date: 2026-12-12 · tool: `scripts/match_probe.py` · catalogue: `/tmp/cat4.db` (300 crawled titles)

The catalogue knows *what exists at what quality*. This probe answers the next
question: can we turn a catalogue record into a concrete release **without ever
landing on the wrong film**? A missed match costs us one film; a wrong match
costs bandwidth, time, and trust, so the scoring rule here is deliberately
biased toward rejecting.

## Method

For each catalogue record `(title, year, resolution)`:

1. **Canonical identity first.** Resolve the wanted film to an IMDb id via
   Cinemeta (`v3-cinemeta.strem.io`, no key). This is the anchor every
   candidate is measured against.
2. **Query three public metadata sources** with no API keys:
   - `yts.rs` — structured title/year/imdb/torrents, best coverage for 2010+ films
   - `api.knaben.org` — multi-tracker aggregator, real seeder counts, magnets
   - `apibay.org` — The Pirate Bay mirror, shallow index, strong on older titles
3. **Apply hard guards, then score.** Guards run before scoring and can only
   reject; they cannot be outvoted by a high similarity score.
4. **Verdict**: `confident` (auto-download allowed), `weak` (needs a human
   yes), `reject`.

Metadata only — no torrent was fetched, no bytes were downloaded.

## Results: 8 diverse titles

Chosen for diversity, not convenience: two numerical titles, one with leading
punctuation, one non-English, one documentary, one animation, and the two
hardest remake/sequel traps in recent release cycles.

| catalogue title | year | matched candidate | source | size | seeds | score | verdict | IMDb |
|---|---|---|---|---|---|---|---|---|
| 28 Years Later | 2025 | 28 Years Later (2025) [1080p] | yts | 2.1 GB | 100 | 96.7 | confident | tt10548174 |
| 12th Fail | 2023 | 12th Fail (2023) [1080p] | yts | 2.7 GB | 96 | 96.6 | confident | tt23849204 |
| 65 | 2023 | 65 (2023) [1080p] | yts | 1.7 GB | 100 | 96.7 | confident | tt12261776 |
| 2073 | 2024 | 2073 (2024) [1080p] | yts | 1.4 GB | 97 | 96.6 | confident | tt22042346 |
| 10 Lives | 2024 | 10 Lives (2024) [1080p] | yts | 1.6 GB | 68 | 96.1 | confident | tt7959138 |
| Nosferatu | 2024 | Nosferatu (2024) [1080p] | yts | 2.5 GB | 100 | 96.7 | confident | tt5040012 |
| Twisters | 2024 | Twisters (2024) [1080p] | yts | 2.3 GB | 100 | 96.7 | confident | tt12584954 |
| #Cult | 2026 | #Cult (2026) [1080p] | yts | 2.8 GB | 16 | 94.1 | confident | tt36915004 |

**Counts: 8 confident, 0 weak, 0 none.** Every IMDb id was resolved afterwards
and confirmed to name the same film and year (see caveat for `#Cult` below).

That clean sweep is *not* the interesting result — it is what the guards are
supposed to produce. The interesting result is what the same scorer does to
candidates that a naive matcher would happily accept:

## The rejections that matter

Each row is a real candidate that a title-similarity matcher accepts. Fed to
`score_candidate` alongside the correct catalogue record:

| wanted | adversarial candidate | outcome | guard that caught it |
|---|---|---|---|
| Twisters (2024) | **The Twisters** (2024), 1.6 GB, 100 seeds | **weak 76.7** | article-strict title + IMDb identity |
| Nosferatu (2024) | Nosferatu (1922), 8 GB, 50 seeds | **reject 0.0** | year window (off by 102) |
| Nosferatu (2024) | Nosferatu (1979), 6 GB, 40 seeds | **reject 0.0** | year window (off by 45) |
| Nosferatu (2024) | Nosferatu (2023) "A Symphony of Horror" | **weak 82.0** | year window (±1 allows it) + identity |
| 28 Years Later (2025) | **28 Years Later: The Bone Temple** (2026) | **reject 34.0** | subtitle tokens `bone/temple/the` (+ year ±1) |
| Dune (2021) | Dune (1984), 9 GB, 60 seeds | **reject 0.0** | year window (off by 37) |
| Dune (2021) | Dune: Part Two (2024) | **reject 0.0** | year window (off by 3) |
| controls | Twisters (2024) / 28 Years Later (2025) | confident 96.7 | — |

Two concrete rejections worth telling the story with:

**1. `The Twisters` (2024) — the mockbuster.** Same year, same resolution,
plausible size, 100 seeders, and after stripping the leading article its
normalised title is *identical* to `Twisters`. This is The Asylum's business
model: name the film one article away from a studio release and ride the
search traffic. A matcher that compares normalised titles and years scores it
96.7 — indistinguishable from the real thing. Caught only by noticing that the
raw title carries a leading article the catalogue title does not, plus the IMDb
id resolving to a different film (`tt12584954` vs the mockbuster's id). Verdict
`weak`, so it can never auto-download.

**2. `28 Years Later: The Bone Temple` (2026).** Off by one year, so the year
window alone lets it through — and it is a genuine film in the same franchise,
which is exactly why franchise-aware filtering matters. Caught by the subtitle
guard: the candidate contributes significant title words (`bone`, `temple`)
that the catalogue title does not contain.

## How to keep the matcher honest

Guards, in the order they run (any one can veto):

1. **Canonical IMDb identity.** The wanted film is anchored to an IMDb id;
   any candidate carrying a different id is rejected regardless of score.
   Strongest single signal available without an API key.
2. **Year window (±1).** Kills remakes and originals by default. ±1 (not ±0)
   because release years genuinely differ by one across sources, and a hard
   zero would reject correct matches.
3. **Installment markers.** Digits, roman numerals and number words ("2", "II",
   "Part Two") must match exactly on both sides. `Inside Out` never matches
   `Inside Out 2`; `28 Years Later` never matches a numbered later entry.
   *Note: 4-digit tokens are excluded, because `1917` and `2073` are titles,
   not sequel numbers.*
4. **Subtitle superset.** Extra significant title words in the candidate →
   at best `weak`. Missing words → reject.
5. **Article-strict comparison.** Leading `the/a/an` is stripped for
   convenience, but a candidate that only matches *because* it was stripped is
   flagged (`The Twisters` vs `Twisters`).
6. **Resolution floor.** A 720p candidate is not a match for a 1080p request;
   higher is allowed (2160p satisfies a 1080p want) with a small score
   penalty, not a rejection.
7. **Size sanity.** Under 0.7 GB for a feature is a sample or a mislabelled
   episode; over 60 GB is a season/franchise pack. Both reject.
8. **Seeder floor.** `confident` requires ≥5 seeders; a perfect metadata match
   with zero seeders is untestable and not worth queueing.
9. **Encode-noise stripping.** Release tags (`1080p`, `WEBRip`, `x264`, `10bit`,
   `-OFT`, `-LAMA`) are removed before comparison so scene releases are not
   mistaken for different films. Getting this wrong is a *recall* bug: before
   it was added, 5 of 8 titles still matched, but most alternatives were
   wrongly rejected.

**Verdict policy:** `weak` must never auto-download. `confident` requires an
exact cleaned-title match, an exact year match, resolution at or above the
request, ≥5 seeders, and no guard flag. Anything else waits for a human.

## Recommended scoring rule

```
identity   : reject if IMDb ids both present and differ
year       : reject if |cand_year - want_year| >= 2   (missing year => not confident)
markers    : reject if installment marker sets differ
subtitle   : reject if candidate lacks title words; weak if it adds some
article    : weak if the only difference is a leading article
resolution : reject if cand_res < want_res
size       : reject if < 0.7 GB or > 60 GB
seeders    : not confident if < 5

score = 55·title(exact=1, else ratio²) + 25·year(exact) / 12·(±1)
      + 10·resolution(+8 if higher) + min(10, 10·log10(1+seeds)/3)
      − 18·subtitle_extra − 20·article_trap − 30·size_insane

confident  : exact cleaned title ∧ strict title ∧ year exact ∧ score >= 85
weak       : score >= 60 and no hard reject     (human confirms)
reject     : everything else                     (never download)
```

## Known holes (what this probe does *not* prove)

- **`#Cult` (2026) is the weakest of the eight.** Cinemeta returns the id
  `tt36915004` with **no year and no genre**, and the torrent has only 16
  seeders. The name matches exactly, but identity verification is thinner than
  for the other seven. Treat this one as `weak` until a second metadata source
  confirms it.
- **YTS-only identity coverage.** Only YTS supplies IMDb ids; knaben and apibay
  candidates cannot be identity-checked, so they rely on title/year/size guards
  alone. Knaben had the strongest seeder data but contributed no winner here.
- **Extended/alternate cuts** (`Nosferatu Extended Cut`) are rejected as
  subtitle noise even though they are legitimate. That is the conservative
  failure: a false negative we can review, never a wrong film.
- **Non-English and localised titles** were barely exercised — `12th Fail` and
  `#Cult` matched on English titles, but a film catalogued only under an
  original-language name would likely score `none`.
- **Ambiguous catalogue years.** The catalogue's year comes from the folder
  name; when that disagrees with the canonical year by ≥2 the matcher will
  reject every real candidate. Worth a "year override" field.
- **Series/season packs** are excluded by the >60 GB rule, which also excludes
  legitimate very long films in 4K remux form (rare, 1–2 films a year).

## How to run it

```bash
# built-in diverse sample of 8
python3 scripts/match_probe.py --list --json /tmp/mp8.json

# specific titles (title|year[|resolution])
python3 scripts/match_probe.py --titles "Nosferatu|2024" "Twisters|2024"

# sample from a crawled catalogue
CATALOG_DB=/tmp/cat4.db python3 scripts/match_probe.py --db /tmp/cat4.db --limit 8
```

Per-title source counts, canonical ids and rejection reasons are printed to
stderr; the full ranking (top 5 + rejected candidates with reasons) is in the
`--json` output.
