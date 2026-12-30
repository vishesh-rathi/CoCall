# Bedrock managed Knowledge Base: provision and trial ingest

Status: ready-for-human
Type: research
Layer: L2

## What

Set up what ADR 0010 builds on, then learn how it behaves before any code depends on it. The chunking strategy can't be changed once the data source exists, so this ticket fixes it.

**Provision (in `ap-south-1`):**

- An S3 bucket for original Materials. It's private, encrypted, and has no public access.
- One Bedrock **managed** Knowledge Base, with managed embedding and reranking and "Visual content in documents" enabled.
- One Custom data source (`MANAGED_KNOWLEDGE_BASE_CONNECTOR`, type `CUSTOM`). It gets ingested with `IngestKnowledgeBaseDocuments` and is never synced.
- An IAM user or role for the backend, limited to: `s3:PutObject`/`GetObject`/`DeleteObject` on the bucket, plus `bedrock:Retrieve`, `IngestKnowledgeBaseDocuments`, `GetKnowledgeBaseDocuments` and `DeleteKnowledgeBaseDocuments` on that Knowledge Base.

**Console choices.** Checked against the AWS managed KB docs (2026-12-01).

| Setting | Choose | Why |
|---|---|---|
| KB name | `cocall-materials` | |
| Embeddings model | **Managed embeddings model** | Can't be changed after creation. Marengo (a Bedrock model) drops text chunking and the managed reranker, and needs a second bucket. A custom text model also loses the reranker. |
| Multimodal storage destination | (only appears for Marengo) | |
| KMS keys | defaults | |
| IAM permissions | Create a new service role | |
| User identity for retrieval | leave the default (User ID from request) | Only matters for data sources with ACLs on. Ours has none: the backend's one search function is the boundary (ADR 0010). It can be changed later (`UpdateKnowledgeBase`). |
| Data source type | **Custom** | Ingested with `IngestKnowledgeBaseDocuments`, never synced. Up to 25 documents per call. |
| Crawl ACLs | Disable | With ACLs on, a document ingested without an ACL is never returned. |
| Content indexing (data source → Advanced configurations) | turn on **Visual content in documents** | Charts and embedded images in PDFs. Audio and video stay off. |
| Chunking (data source → Content parsing and chunking) | **Default** (300 tokens, 20% overlap) for the first data source | Can't be changed once the data source exists. See the comparison below. |
| Parser | Managed parser (`SMART_PARSING`) | The only one managed KBs allow. |
| Document deletion safeguard | Off | Not supported for Custom. |
| Application logs | keep CloudWatch delivery | Ingest failures (`FAILED`, `PARTIALLY_INDEXED`) are diagnosed here. |
| Audio/video segmentation | ignore | |

**Chunk comparison without recreating the KB:**

- A KB holds up to 200 data sources. Add two more Custom data sources, fixed-size 600 and 1,000 tokens, each with 20% overlap.
- Ingest the same trial files into all three. Each copy gets an extra inline attribute `trial_chunking` so a Retrieve filter can select one variant.
- Keep the winner. Delete the other two data sources and their documents.

**Trial ingest.** Ingest each of the following as we plan to (split per page or sheet, from S3, with inline metadata `meeting_id`, `material_id`, `shareable`, `page` or `sheet`):

- a table-heavy PDF
- a chart-heavy deck converted to PDF with headless LibreOffice
- a multi-sheet XLSX
- a CSV
- a Hinglish text file

Then record, in Comments:

1. **Time to `INDEXED`:** for one page, and for a 500-page PDF.
2. **Retrieve results for tables and spreadsheet rows:**
   - Is the header kept with the rows?
   - Is a whole table returned?
3. **Retrieve results for figures:**
   - Is there text describing the chart?
   - Does `byteContent` come back?
4. **Whether the inline metadata comes back** on each result. This matters most for `page`/`sheet`, which we need for Citations.
5. **Whether a filter on `meeting_id` plus `shareable = true` works** as documented.
6. **Chunk size:**
   - Compare the default (300 tokens, 20% overlap) with fixed-size 600 and 1,000 on the same 10 questions.
   - Pick one, using the separate data sources described above. Delete the rest.
7. **Whether PPTX can be ingested directly.** The managed docs mention it only for embedded visuals, and the format list leaves it out. If it can't, the LibreOffice conversion stays.
8. **Retrieve latency from India.**

## Acceptance

- [x] The resources exist, and their identifiers are listed in `.env.example` as settings (names only, no secrets).
- [ ] Each of the eight findings above is recorded with what was observed.
- [ ] Chunk size is chosen, and only that data source remains. ADR 0010 gets a line saying which, and why.

## Comments

**Finding 7, PPTX ingested directly (measured 2 Dec 2026, throwaway meeting id, cleaned up after).**

- A whole 10-slide deck (text, a table, a chart, speaker notes, a picture of text) and one-slide PPTX files cut from it were all accepted: `_file_type` `PPT`, `INDEXED` (whole deck in 45 s, one-slide files in about 6 min).
- Every Retrieve result for them was the single character `"a"`, whatever the question. Nothing of the deck is indexed, and no slide location comes back (only our `customDocumentLocation` id and inline attributes).
- Controls in the same run: a plain-text document and a PDF with the same facts came back whole.
- A PNG holding only text (`Platinum SLA guarantees 99.95% uptime`) came back as a description that includes the text; a PDF holding only an image of text came back as that text. Both indexed in 10 s.
- So decks can't go in as PPTX. They are now read in Python: each slide's text as `text/plain`, each distinct picture as PNG or JPEG under 3.75 MB, all at `slide N` (ADR 0010). LibreOffice is gone.
- Scale: reading a 1,000-slide deck once takes a few seconds; one-slide PPTX files would have needed the deck re-read per slide (about 5 minutes) for content AWS ignores anyway.
