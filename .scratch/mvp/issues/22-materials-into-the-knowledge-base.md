# Meeting Materials go into the Knowledge Base, with an Indexing state

Status: done
Layer: L2
Blocked by: 21

## What

Replace "convert to text and keep in Postgres for context" (ticket 12, ADR 0006) with ingestion into the Bedrock managed Knowledge Base (ADR 0010). Upload, Internal/Shareable and permissions behave as today.

- **Store the original:** the uploaded file goes to S3 under the meeting and Material. This is what the Panel downloads and what a restore re-ingests (ticket 24).
- **Split before ingest**, so every Citation can name a location:
  - PDF: one document per page, metadata `page = N`.
  - PPTX: ~~converted to PDF with headless LibreOffice~~ read slide by slide in Python since 2 Dec 2026: each slide's text, and each distinct picture as an image document, at `slide N` (ADR 0010).
  - XLSX: one document per sheet (`sheet = name`).
  - CSV: one document (`sheet = file name`).
  - DOCX, TXT and MD: one document each. MD is sent as `text/plain`.

  Encrypted files are refused with a clear message, as today.
- **Ingest:** each split document goes to S3 and then `IngestKnowledgeBaseDocuments`, at most 25 per call. Each carries inline metadata: `meeting_id`, `material_id`, `shareable`, and `page` or `sheet`. Document ids are deterministic (`{material_id}/{page}`), so re-ingesting overwrites rather than duplicating.
- **Indexing:** a Material is Indexing until every one of its documents reports `INDEXED` through `GetKnowledgeBaseDocuments`, polled in the background.
  - `FAILED` or `IGNORED` on any document marks the Material failed, with AWS's reason. `PARTIALLY_INDEXED` counts the same way.
  - The Panel shows Indexing, Ready or Failed beside each Material.
- **Shareable switch:** toggling Internal/Shareable updates the `shareable` metadata on every one of the Material's documents. Until the update is confirmed, the Material counts as Internal for the meeting audience; it never counts as Shareable early.
- **Keyterms (ticket 13):** still use local text extraction (`materials/conversion.py`). That text is used only for keyterms and is no longer stored for answers.
- **Remove the old budget:** the per-meeting `MAX_MEETING_MATERIALS_CHARS` budget and its 413 go away. The per-file upload limit stays.
- **One adapter:** only one module talks to AWS (S3 and Bedrock), like `sarvam/` and `recall/`. Everything else depends on a small protocol, so tests use a fake.

## Acceptance

- [x] A 500-page PDF becomes 500 documents with the right `page` metadata. A deck gets slide numbers. A workbook gets one document per sheet.
- [x] A Material reads Indexing until all its documents are `INDEXED`, then Ready. A failed document shows Failed with the reason.
- [x] Switching to Shareable updates the metadata, and the Material isn't treated as Shareable before that's confirmed.
- [x] Re-uploading or re-ingesting a Material leaves no duplicate documents.
- [x] Keyterms still reach new Sarvam streams.
- [x] Only the Owner and Delegates can upload, switch or download. This is unchanged and still enforced by `meetings`.
- [x] `docs/agents/architecture.md` describes the new adapter and the flow.

## Comments

**2026-12-01: implemented**

Implemented: `app/aws/` (the only AWS adapter), `materials/documents.py` (splitting), the Indexing state and follower, re-ingest on a sharing switch, and the file link (`GET .../materials/{id}/file`, which redirects to a 5-minute S3 link).
- **Deviation:** document places live in our own `materials.locations`, not in `page`/`sheet` attributes. Document n is `locations[n - 1]`, so a Citation never depends on AWS echoing metadata back, which is undocumented. The inline attributes are `meeting_id`, `material_id` and `shareable`.
- **Batches are 10 per request,** the API reference's limit; the user guide's 25 is a quota.
- ~~**Decks need LibreOffice (`soffice`) on the server.**~~ No longer: decks are read in Python (ADR 0010).
- **Verified against fakes and botocore's request stubs only.** The first real upload is the live check (ticket 21's trial).
