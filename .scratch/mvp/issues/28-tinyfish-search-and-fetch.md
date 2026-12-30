# Web search and fetch through TinyFish, with privacy-safe queries

Status: done
Layer: L3b
Blocked by: 19

## What

The web half of the Verifier needs a search provider (ADR 0012). Each layer passes its finish line before the next starts, so this begins after L3a passes.

- **TinyFish adapter.** A `tinyfish/` module is the only one that calls TinyFish Search and Fetch, behind a small `WebSearch` protocol so a provider swap is contained.
  - **Search** returns title, snippet, URL, site and date.
  - **Fetch** returns the page text, final URL, and published date when detectable.
  - Every response is validated.
  - TinyFish's rate limits are 30 searches per minute and 1,000 fetches per day on the free tier. Hitting a limit (429 `free_allowance_exhausted`, 402) is logged, and the Claim's web Finding becomes Unverifiable. Calls are never retried in a loop.
- **Query building (privacy).** The fast model turns a Web-eligible Claim into a search query for the **fact, not the Claim**: "RBI repo rate", never "repo rate is 6.5%". It has three rules:
  - The query never contains the spoken figure.
  - It never contains a participant's or the client's name. A deterministic check against the meeting's participant names and the Materials' client name drops any query that does.
  - It never contains Material text or Transcript excerpts.
- **Exclusions.** A short list of excluded site types (forums, social media, Q&A sites, user-generated pages) goes to `exclude_domains`.
- **Per-meeting switch.** The Owner gets a "Web checks" switch per Meeting, on by default. When it's off, nothing is sent to TinyFish.

## Acceptance

- [x] A Claim containing "6.5%" yields a query without "6.5". A query naming a participant or the client is never sent, checked by a test.
- [x] With Web checks off, no TinyFish call is made for that Meeting.
- [x] A rate-limit response leaves the Claim's web Finding Unverifiable and is logged.
- [x] Only `tinyfish/` imports the TinyFish client. `docs/agents/architecture.md` lists it.

## Comments

**2026-12-01: implemented**

Implemented `app/tinyfish/` against `api.search.tinyfish.ai` (GET) and `api.fetch.tinyfish.ai` (POST), authenticated with `X-API-Key`.
- **Limits:** 402 and 429 are logged and never retried.
- **Query safety:** queries are refused deterministically if they carry a figure from the Claim or any word of a participant's name.
- **Gap:** CoCall has no record of the client's name, so only participant names are checked. The model is told not to name the parties, and call 2 has already kept party facts off the web.
- **Per-meeting switch:** `PATCH /api/meetings/{id}` with `{"web_checks": bool}`, Owner only.

**2026-12-05 (spec review P-L3-2):** the client's name is now checked too. The Owner may name the client company on joining or in the meeting's settings (`meetings.client_name`, migration 0015). `MeetingRepository.private_names` gives it to the Verifier's `is_private_safe` and to answers' `private_safe_query`, beside the participants' names. A web query carrying any word of it (over two letters) is never sent. A meeting with no client named relies on the routing gate as before. Names that appear only in the Materials are still not checked.
