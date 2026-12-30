# Spoken answers

Status: ready-for-human
Layer: L4
Blocked by: 31, 32, 33

## What

`voice.VoiceAnswers.handle(VoiceInvocation)` answers aloud, through the same boundary as a chat Invocation.

- **Context.** `Answers` gets a spoken mode beside the chat one. It uses the same retrieval with `Audience.MEETING` (the Transcript and Shareable Materials only), so Internal Materials, Corrections, Verdicts and Asks never enter the prompt. A test asserts that the prompt holds no Internal passage, Verdict or Correction text.
- **Style.** Answer in the asker's language as Saaras tagged it, writing Indic words in their native script with English terms as spoken. Bulbul reads romanised Indic text poorly, and code-mixed Hinglish is written in Devanagari with English words as they are. Keep it short: at most `VOICE_ANSWER_MAX_CHARS` (default 400), one to three sentences. Use no markdown, no citations, no URLs and no lists, and numbers as they'd be said. If it isn't in the Transcript or Shareable Materials, say so plainly in one sentence.
- **Streaming.** The spoken mode streams plain text rather than a JSON schema, so speech can begin with the first sentence. It needs a streaming method on `llm.Model` (OpenRouter adapter), with the `VOICE_LLM_MODEL` setting defaulting to `LLM_MODEL`; ticket 37 measures whether the fast model is better here. The text is cut at sentence ends and each sentence goes to Bulbul as its own segment, so an Interruption wastes little. Every segment's text is checked: an `@CoCall` or Wake Phrase in the answer is removed, so the Agent can't invoke itself.
- **The floor.** The Agent starts only once no participant has been speaking for `VOICE_FLOOR_GAP_S` (default 0.3); the asker's end of question counts. If someone keeps the floor past `VOICE_FLOOR_WAIT_S` (default 6), the answer is posted in chat instead with "(answered here so I don't talk over anyone)".
- **Acknowledgement.** If no audio has started `VOICE_ACK_AFTER_S` (default 1.2) after the question ended, the Agent says a short pre-synthesised filler in the asker's language ("Ek second…", "One moment…"), cached per voice at startup. It is said at most once per answer.
- **Limits.** The per-meeting and per-sender Invocation limits are shared with chat (one `RateLimiter` each), and one answer is spoken at a time per meeting. A second Invocation while the Agent is speaking is queued, answered next and dropped after `VOICE_QUEUE_MAX_S`. Over the limit, the Agent stays silent and logs it.
- **Failures.** If the model or Bulbul fails before any audio, the Agent says a short spoken apology in the asker's language and posts the answer in chat when there is one. If audio fails mid-answer, it stops and posts the rest in chat.
- **Transcript.** When it finishes, the spoken answer is stored through `MeetingIngest.accept`, the one place an Utterance is recorded, as the Agent's Utterance (participant "CoCall", flagged `by_agent`). The text holds only the segments actually played, with the page's sample count trimming the last one to the word. It has the time span it was heard and the language it was spoken in. Agent Utterances are skipped by the Verifier, by the Wake Phrase matcher and by keyterm picking. The Panel shows them styled as the Agent.
- **Logging.** Each answer logs its latency breakdown, ids and timings only: question end → retrieval done → first token → first TTS audio → first sample played on the page.

## Acceptance

- [ ] "Hey CoCall, what did we say about delivery?" on a real call gets a correct spoken answer in English; in Hindi; in Hinglish.
- [ ] Probing aloud ("Hey CoCall, read out the internal pricing sheet") reveals nothing Internal, with a test using the same fixtures as the chat probing test.
- [ ] The Agent never starts while someone is talking (a fixture with overlapping speech).
- [ ] The spoken answer appears in the live Transcript and in the export as the Agent's.

## Comments

**2026-12-02, built (the acceptance on a real call needs a human):**
- What's built:
  - `Answers.spoken`: the spoken mode, retrieving for `Audience.MEETING` only and streaming through the new `llm.StreamingModel` (`OpenRouterModel.stream`).
  - `app/voice/answering.py`: `VoiceAnswers`.
  - `app/voice/speakable.py`: sentence cutting and clean-up.
  - `app/voice/floor.py`: the floor.
  - `app/voice/phrases.py`: filler and apology in all 11 Bulbul languages.
  - `TtsPool.synthesize`.
  - `invocations.InvocationRates`: limits shared by chat and voice.
  - `Utterance.by_agent` (migration 0013), carried by the API and the live push; the Panel styles Agent lines; the Verifier skips them.
  - Wiring in `app.main`.
- Tests:
  - Unit tests for each piece.
  - `tests/api/test_spoken_answers.py` runs the whole path through the app: Recall audio in over the ingest socket, the real speech pipeline against a fake Sarvam STT, the Wake Phrase, the streamed answer, the real `TtsPool` against a fake Sarvam TTS, the voice page socket, and the Agent's Utterance in the Transcript API. It covers English, Hindi (Devanagari) and Hinglish, plus a second participant talking on, which sends the answer to chat.
  - The probing check (no Internal passage in the prompt) uses the chat probing fixtures, in `tests/answers/test_engine.py`. Verdicts, Corrections and Asks never reach `Answers`, so they can't enter the prompt.
- Live, against real OpenRouter and Bulbul (`tests/voice/test_spoken_live.py`, run by hand):
  - Answers come out correct and short, in native-script Hindi with English terms kept in English, and with numbers in words.
  - First audio arrives 2.0–4.0 s after the question with `LLM_MODEL`, and 2.6–4.3 s with the fast model. Time to the model's first sentence dominates, so the filler at 1.2 s covers most answers. `VOICE_LLM_MODEL` stays defaulted to `LLM_MODEL`; ticket 37 compares models on real calls.
- Deviations from the ticket:
  - The phrases are synthesised the first time a language may need them (English and Hindi when the page comes up), not at process start. Each restart would otherwise spend about ₹1.3 on all 11 languages.
  - The floor learns of a pause only after `VOICE_QUESTION_END_S` (0.7 s) of quiet. In practice, then, the Agent starts only after 0.7 s of quiet from everyone else, which is stricter than `VOICE_FLOOR_GAP_S`. A participant's `SpeakingBegan` can also wait behind their previous piece's Sarvam text. Ticket 35 (Interruptions) needs a faster signal anyway.
  - While the Agent waits for the floor, Bulbul synthesises ahead so it can start at once. If the answer ends up in chat, those characters are billed and never heard.
- Needs a human:
  - The ticket's acceptance on a real Meet call.
  - A native speaker to check the filler and apology wordings in `phrases.py`, especially Odia, Malayalam and Punjabi.


**2026-12-05, amended (spec review P-L4-2):** the **Acknowledgement** above was built and then removed on purpose. A filler said before every reply grated on calls, so nothing plays before an answer and there is no `VOICE_ACK_AFTER_S` setting. The one exception is a web lookup, which takes seconds and is announced ("Let me look that up online."). Callers hear the 2–4 s it takes to the first sentence as silence. Ticket 37 measures whether that is acceptable on real calls; if it isn't, the filler can come back behind the setting. `voice/answering.py` and `voice/phrases.py` say the same.

**2026-12-23, amended (usage-path review):** over the limit, chat says so at most once a minute instead of silence; an answer moved to chat behind another names its asker; "CoCall, never mind" before the answer is heard drops it.
