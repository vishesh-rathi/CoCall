# Web-eligible Claims are verified against Trusted Sources through TinyFish

The Verifier checks the seller's own facts against Meeting Materials, but general facts (markets, regulation, competitors, public figures) need the web, and Materials can be stale about them. So each Web-eligible Claim (ADR 0011) gets two Findings in parallel, one from Materials and one from the web, each with its Citation. They combine into the Verdict: when both settle the Claim and disagree, the Verdict is Conflicting Sources, shown with both Citations and a disclaimer to check, never as a Correction. The Materials Finding is shown alone if the web one takes more than a few seconds, and the Verdict is updated when it comes.

## Evidence rules

- Only a **Trusted Source** counts: the entity's own site, an official authority, or an established reference or news organisation. The judge decides this from a prompt with worked examples rather than a curated domain list, because many facts have no official domain of their own. It must state why the source is trusted, and the Panel shows the domain and that reason. Forums, social media, Q&A sites and user-generated pages never count.
- Every result page is fetched in full and the quote must be found on that page, not only in a search snippet.
- A web **Contradicted** Finding needs one Trusted Source with the same entity, the same measure and the same period, a figure outside the precision the speaker used ("around 30%" against 28.6% is Supported), and high confidence. Anything less is Unverifiable. Web **Supported** needs the first three.
- A figure without a stated date can support a Claim but never contradict one. Every web Citation shows the date the page gives.

## Privacy

- Only Web-eligible Claims are searched.
- The query is the fact, not the Claim: "RBI repo rate", never "repo rate is 6.5%". This keeps the spoken figure in, and avoids pulling pages that merely agree with it. It may name a recent year.
- Names of participants and the client are removed. Material text and Transcript excerpts are never sent.
- The Owner can turn web checks off per meeting. They are on by default.

## Provider

TinyFish Search and Fetch: free, snippets with URLs, about 0.6 s median by their own figures, domain filters, and a published date where detectable. Its terms let it keep queries and train on them with no opt-out, it holds ISO 27001 but not SOC 2, and it is hosted in the US. That is accepted because the privacy rules above leave only ordinary public-fact queries. Search sits behind its own interface.

## Consequences

- Before the first paying customer: either an enterprise agreement with TinyFish excluding training on our queries, or another provider.
- The free tier allows 30 searches per minute and 1,000 page fetches per day, enough for development but not for many busy calls.
- Web verification has its own finish line, after the Materials Verifier passes L3, so a false Correction can be traced to one half.
