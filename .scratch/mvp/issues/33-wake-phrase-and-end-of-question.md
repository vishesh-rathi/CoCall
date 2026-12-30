# Wake Phrase detection and end of question

Status: ready-for-human
Layer: L4
Blocked by: none

## What

Noticing that someone is addressing the Agent aloud, and when their question has ended, fast enough for the 1.5 s budget. This happens in the per-participant pipeline (ADR 0015), only for meetings with voice on.

- **Early text.** While a participant speaks in a voice meeting, the detector also cuts a piece at every pause of `VOICE_PIECE_PAUSE_S` (default 0.5). Sarvam's text for each piece arrives within a few hundred ms. Pieces still join into one Utterance exactly as today, so the Transcript's Utterance boundaries don't change. The pipeline publishes each piece's text as a `SpeechHeard` event (meeting, participant, text, language, timing) on a per-meeting hub, beside the Utterances.
- **Matcher.** `voice.wake.addressed(text, language)` returns the remaining question, or None. It is a pure function. It matches "Hey/Hi/OK/Okay/Arre CoCall", or just "CoCall" followed by a pause or punctuation, at the start of the Utterance or of a sentence, across the scripts Sarvam writes it in:
  - Latin, in its usual spellings: "co call", "co-call", "cocall", "ko kol"
  - Devanagari (कोकॉल, को कॉल, कोकोल)
  - Bengali, Tamil, Telugu, Kannada, Malayalam, Gujarati, Gurmukhi and Odia renderings, collected from real recordings rather than guessed
  - Fuzzy matching is limited to edit distance 1 on the normalised form.
  - A mention mid-sentence ("we use CoCall for this") is not an Invocation.
- **Keyterm.** "CoCall" is always one of the meeting's Sarvam keyterms, counted within the 50.
- **End of question.**
  - Once addressed, the question ends at the asker's first pause of `VOICE_QUESTION_END_S` (default 0.7) after at least one word of question, or at `VOICE_QUESTION_MAX_S` (20 s).
  - If they say only the Wake Phrase and pause, the page plays a short listening chime and shows "Listening…". The next speech from the same participant within `VOICE_LISTEN_WINDOW_S` (default 6) is the question. Silence past that drops back to idle without a word.
- **Output.** A `VoiceInvocation(meeting_id, participant, question, language, ended_at)` is handed to voice answering (ticket 34) as a plain callable wired in `app.main`, as ingest does with `answer_chat`.
- **Never an Invocation:**
  - the Agent's own Utterances
  - speech while the meeting's voice is muted
  - a participant over `INVOCATIONS_PER_SENDER_PER_MINUTE`

## Acceptance

- [ ] Unit tests for the matcher cover every script above, plus Hinglish ("CoCall, pricing kya bola tha?") and the negatives: a mention mid-sentence, "co-calling", "local", "cold call".
- [ ] Recorded fixtures: from the end of the question to the `VoiceInvocation`, at most `VOICE_QUESTION_END_S` + 400 ms with the fake Sarvam.
- [ ] **Accuracy check:** re-transcribe the L1 Hinglish recording with and without the 0.5 s pieces and compare word errors. If they are clearly worse, cut early only the first piece of each Utterance and the pieces after the Wake Phrase, and record which was kept.
- [ ] Billed Sarvam audio per meeting doesn't rise (same audio, more flushes). The existing billed-audio log line confirms it.

## Comments

**2026-12-02, built (the accuracy and billing checks need a human):**
- What's built:
  - `app/voice/wake.py` and `app/voice/listening.py`.
  - The `SpeakingBegan`, `SpeechHeard` and `SpeakingPaused` signals from `speech`.
  - Voice-mode piece cuts in the detector.
  - "CoCall" always first in the keyterms.
  - Wiring in `app.main`: the chime and "Listening…" on the page; a `VoiceInvocation` is logged until ticket 34.
- With the fake Sarvam, it takes about 0.87 s from the end of the question to the `VoiceInvocation` (the bound is 1.1 s).
- Voice-on and voice-off give the same Utterance boundaries and the same billed audio.
- Behaviour change for every meeting: running out of time waiting for Sarvam's text no longer ends an Utterance in progress early. Only `SPEECH_TURN_PAUSE_S` without audio ends one.
- Known limits:
  - `VOICE_QUESTION_MAX_S` is checked when a piece's text arrives, not on a timer.
  - Chat and voice keep separate per-sender limits.
  - With voice on, a speaker who sends no audio for 0.7 s counts as paused.
- Still open:
  - The Hinglish accuracy comparison with and without 0.5 s pieces.
  - The billed-audio check on a real call.
  - Collecting real Bengali, Tamil, Telugu, Kannada, Malayalam, Gujarati, Gurmukhi and Odia renderings of "CoCall". The current ones are best guesses.

**2026-12-05, amended (spec review P-L4-7):** the known limit "Chat and voice keep separate per-sender limits" no longer holds. Ticket 34 made them share one `RateLimiter` per meeting and one per sender (`invocations.InvocationRates`), as its Limits bullet asks. `docs/agents/architecture.md` says so too.

**2026-12-23, amended (usage-path review):** a question that goes on after its pause (the same Utterance) is asked again whole and replaces the first part; one voice in two microphones is asked once; a piece Sarvam finds no words in (`NoWordsHeard`) ends a question and frees the floor, so steady noise no longer holds either.
