# Web Findings from Trusted Sources, and Conflicting Sources

Status: done
Layer: L3b
Blocked by: 27, 28

## What

Each Web-eligible Claim gets a web Finding in parallel with its Materials Finding (ADR 0012).

**Judging trust.** The frontier model judges search results and fetched pages under the rules below.

- **Trusted Source.** It decides whether each source is a Trusted Source, from a prompt with worked examples.
  - A Trusted Source is the entity's own site, an official authority (regulator, statistics office, exchange filing), or an established reference or news organisation.
  - It must state the **reason** the source is trusted.
  - Sources on the excluded list never count.
- **Quote from the fetched page.** The quote must be found on the **fetched page text**, not only in the snippet, compared as the Materials quote guard does. Otherwise the Finding is Unverifiable.
- **Supported** needs a Trusted Source covering the same entity, the same measure and the same period.
- **Contradicted** needs everything Supported needs, plus:
  - a figure outside the precision the speaker used ("around 30%" against 28.6% is Supported)
  - a date the page gives for its figure
  - high confidence
  - a correction sentence

  Anything less is Unverifiable.

**Combining Findings into the Verdict:**

| Materials Finding | Web Finding | Verdict |
|---|---|---|
| Supported or Contradicted | Unverifiable | same as Materials |
| Unverifiable | Supported or Contradicted | same as web |
| Supported | Supported | Supported |
| Contradicted | Contradicted | Contradicted |
| Supported | Contradicted | **Conflicting Sources** |
| Contradicted | Supported | **Conflicting Sources** |

**Panel.**

- **Web Citations** show the domain, title, URL (opens the page), quoted text, the page's date, and the trust reason.
- **Conflicting Sources** shows both Citations side by side, with a closing disclaimer: the Material and a Trusted Source disagree, so check before relying on either. It is neither a Correction nor a ✓.

## Acceptance

- [x] A web quote not found on the fetched page never yields Supported or Contradicted.
- [x] A source with no date can produce Supported but never Contradicted.
- [x] Different period or measure ("FY24" against "FY25") yields Unverifiable, not Contradicted.
- [x] A Material that disagrees with a Trusted Source yields Conflicting Sources with both Citations and the disclaimer, and no Correction.
- [x] Every web Citation in the Panel opens its URL and shows the trust reason.

## Comments

**2026-12-01: implemented**

Implemented `verifier/web.py`: the Trusted Source judge, and the guard that requires the quote on the fetched page, the same entity, measure and period, and for Contradicted a dated figure, high confidence and a correction. `combined` follows the table, and the Panel shows web Citations and Conflicting Sources.
- **Three pages per Claim:** only the top 3 search results are fetched, to save the 1,000-a-day fetch allowance.
