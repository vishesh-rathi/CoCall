# L1: whole Utterances, code-mixed script, Meeting Transcription export, polished Panel

Status: ready-for-human
Layer: L1
Blocked by: 06, 07

## What

From the first real test call (2026-11-20, Hindi, Gujarati and English):

- **Utterances were cut mid-sentence.** A pause of about 1.1 s while switching language split one sentence into two Utterances with different timestamps. An Utterance now ends only after about 2 s of silence, measured on the bridge's packet clock, so a gap in delivered audio counts as silence too. Past 30 s, a breath-length pause ends it, so a monologue still reaches the Panel in pieces.
- **Hinglish showed only in Devanagari.** Every Utterance now also stores its code-mixed text (every word in Latin script), from Sarvam's transliteration API, added before the Utterance is stored. The Panel toggles between Native and Code-mixed instantly; the API returns both (`text`, `code_mixed_text`). If transliteration fails, the Utterance is kept and shown in native script.
- **The export is a "Meeting Transcription"**: a title, the meeting's details (platform, link, date, time, duration, Owner, participants, languages, script, translation, export time), then one line per Utterance with its local time, grouped under the speaker's name, as the Panel shows it. PDF (default, with embedded Noto fonts shaped by HarfBuzz for every Indic script Sarvam transcribes), DOCX and Markdown; native or code-mixed; optional English translation.
- **The Panel** is redesigned: responsive from phone to 27" monitor, app shell with header, meeting cards, a live transcript with speaker avatars, a status-aware meeting header and an export menu.

- **Native means native (second pass, same day).** Saaras now runs in transcribe mode, so the Native text keeps every word in the script of the language spoken; the code-mixed text is that, romanized, with the language Saaras heard passed to transliteration. The export asks which transcripts to include: Native, Code-mixed, or both in sections of their own. The Panel was rebuilt on Tailwind and shadcn/ui: a monochrome design with colour only for meaning, Geist with Noto for every Indic script, times in a gutter of their own beside the text, talk-time share per speaker, light and dark themes.

## Acceptance

- [ ] On a real call, a sentence spoken with a mid-sentence pause appears as one Utterance.
- [ ] Native shows Hinglish entirely in Devanagari (English words included); Code-mixed shows it, and Gujarati, naturally in Latin script.
- [ ] Exporting "Both" gives a native section, then a code-mixed section, each with the same speakers and times.
- [ ] A PDF export of a Hindi and Gujarati call renders every conjunct correctly and matches the Panel's times.
- [ ] The Panel reads well on a phone, a laptop and a 27" monitor.

## Comments
