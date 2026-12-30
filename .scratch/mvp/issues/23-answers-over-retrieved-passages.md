# Asks and Invocations answer from retrieved passages, with Citations

Status: done
Layer: L2
Blocked by: 22

## What

The Q&A engine (ticket 14) stops putting every Material in context and retrieves passages instead (ADR 0010). It does this for every meeting, whatever its size.

**One search function.** Every search goes through a single function, `search(meeting, audience, query)`.

- It always filters on `meeting_id`.
- For `Audience.MEETING`, it also requires `shareable = true` and skips Materials that are still Indexing or switching.
- No other code calls Bedrock's `Retrieve`.
- AWS calls its own ACL filtering "not a security boundary", so this function *is* our boundary.

**Answering.**

- The question becomes a search query that stands on its own; follow-up Asks resolve "it", "that plan" and the like. We retrieve up to about 20 passages, reranked by AWS.
- The frontier model answers from those passages and the Transcript, through OpenRouter as now.
- The answer cites each passage it used by Material, page/slide/sheet, and the passage text. The model cites a passage by its id, and we check that the id was really retrieved; an unknown id is dropped.
- **No passages found:** the answer says the call and Materials don't cover the question, as today.
- **Material still Indexing:** if any of the meeting's Materials is still Indexing, the answer says so rather than claiming the information isn't there.

**Display.**

- In the Panel, each Ask answer shows its Citations. A Citation expands to the passage and links to the original file at that page.
- In-meeting answers name the Material and page in the chat text, within the chat limit.

## Acceptance

- [x] A test proves a meeting-audience search can never return an Internal Material. It covers an Internal Material, one mid-switch, and one from another meeting.
- [x] An Ask about page 412 of a 500-page PDF cites "page 412" and shows the passage.
- [x] A question asked while a relevant Material is Indexing gets a "still indexing" answer, not a "not found" one.
- [x] Cited passage ids that weren't retrieved never reach the Panel.
- [x] No code path puts whole Materials in a model's context any more. The cached-context path in `llm` is removed if nothing else uses it.

## Comments

**2026-12-01: implemented**

Implemented `MeetingMaterials.search`: our own records pick the visible Materials, the Knowledge Base filter asks for only those, and each passage is checked again. A follow-up is rewritten as a standalone query by the fast model. Citations are passage ids checked against what was retrieved, and kept as JSONB on `asks`. Not found while Indexing returns the "still indexing" answer. The cached `context` path is removed from `llm`.
- **The 500-page acceptance is covered with fakes;** a real check comes in ticket 30.
