# Meeting Materials are retrieved from a Bedrock managed Knowledge Base, not placed in context

Supersedes ADR 0006.

Sellers bring 500–1,000-page PDFs, heavy spreadsheets and chart-filled decks. Placing all of them in every model call wastes tokens on simple questions, and accuracy falls as input grows, most of all when the evidence is worded differently from the question, which is the normal case for a spoken Hinglish Claim checked against an English PDF. So every Ask, chat answer and Verdict now retrieves passages instead, for every meeting, whatever its size; no size threshold switches between the two, so there is no threshold to calibrate.

Retrieval is one Amazon Bedrock **managed** Knowledge Base in `ap-south-1`, shared by all meetings. AWS runs parsing, embedding, hybrid (keyword plus semantic) search and reranking at no extra charge. We call only `Retrieve` and generate on OpenRouter as before (ADR 0008), so our prompts, structured output and quote guard stay ours. A self-built pgvector pipeline was rejected: it is more control for much more calibration, and weaker on visual content.

## How Materials go in

- The original file goes to S3 (`ap-south-1`) and into a Custom data source with `IngestKnowledgeBaseDocuments`, with metadata inline: `meeting_id`, `material_id`, `shareable`, and its location.
- AWS returns no page, slide, sheet or row location for managed Knowledge Bases, so we split before ingest: a PDF into one document per page (`page`), a spreadsheet into one per sheet (`sheet`). Decks are read in Python (`materials.decks`), with no office suite: each slide becomes a text document (title, text, tables, chart data, SmartArt, alt text, speaker notes) plus one image document per distinct picture, all at `slide N`. Measured on 2 Dec 2026: the managed Knowledge Base accepts PPTX but indexes a whole deck, or a one-slide deck, as the single character "a", while it reads text inside PNGs and inside images in PDFs. LibreOffice (deck to PDF, split per page) was dropped with this: it rendered slides faithfully but added a large native dependency to sandbox. The original file stays in S3 for download.
- "Visual content in documents" (image extraction) is enabled.
- Ingest is asynchronous. A Material is Indexing until every one of its documents reports `INDEXED`; answers and Verdicts ignore it until then.
- Keyterms for speech-to-text still come from our own local text extraction, which no longer feeds any answer.

## How Materials come out

- Every search goes through one function that adds `meeting_id = X`, and `shareable = true` for the meeting audience. That function has its own test proving a meeting-audience search never returns an Internal Material; AWS describes its own ACL filtering as "not a security boundary", so the boundary is ours.
- Each result carries the chunk's text, so the Panel shows the retrieved passage with the Material's name and page, slide or sheet, and the quote guard checks the model's quote against that passage.

## Consequences

- AWS becomes a vendor that holds every Material. Cost is $5 per GB of raw files per month plus $1 per 1,000 searches.
- How the managed parser treats tables, spreadsheet rows and figures is undocumented, and chunk size cannot be changed once the data source exists. A one-day trial ingest of one file of each type comes first and fixes the chunk size.
- No chunk spans a page break, so a table that runs across two pages is split.
- No head-to-head comparison with whole-context was run; the L2 and L3 finish lines are the accuracy test.
- The per-meeting 1.5M-character budget goes away. AWS limits apply instead: about 5 MB inline per document (hence S3), 30 MB of extracted text per file, 25 documents per ingest API call (10 in the console).
- Document places ("page 3", "sheet Q3") are kept in our own records by deterministic document id (`{material_id}/{n}`), not read back from AWS's metadata, whose return on managed Knowledge Bases is undocumented (ticket 22).
