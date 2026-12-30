# Meeting Materials go into the model's context in full, not through RAG

Superseded by ADR 0010 (2026-12-01): Materials are now retrieved from a Bedrock managed Knowledge Base for every meeting.

A meeting's Materials, usually a few decks, sheets and specs, are converted to text or Markdown on upload. They are placed in the model's context in full, with prompt caching, for every Verdict, Ask, chat answer and Artifact. There is no embedding model, vector database or retrieval step. This differs from the original PRD's RAG design. At this size, long context is more accurate (no retrieval misses, whole tables visible) and leaves one less system to run. Add retrieval only once a real meeting's Materials no longer fit.
