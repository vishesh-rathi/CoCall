# Interruptions: pause, resume, stop

Status: ready-for-human
Layer: L4
Blocked by: 34

## What

The Agent gives way to anyone who speaks over it, gracefully. Detection uses the per-participant speech detector, so it is a named participant's voice and never the Agent's own (ADR 0015). The thresholds are settings, tuned in ticket 37.

- **Duck.** Voiced speech from any participant for `VOICE_DUCK_AFTER_MS` (default 80) while the Agent is playing sends `duck`, lowering the volume within a frame. A cough or a door, voiced for less than `VOICE_PAUSE_AFTER_MS`, ends the duck with no other effect.
- **Pause.** Sustained voiced speech for `VOICE_PAUSE_AFTER_MS` (default 200) sends `pause`. The page fades out over about 30 ms and keeps the rest of its buffer. Generation and synthesis carry on in the background. Target: silent in the meeting within about 300 ms of the interrupter starting.
- **Decide** when the interrupter's speech ends, from its text (ticket 33's `SpeechHeard`) and length:
  - **Backchannel:** at most `VOICE_BACKCHANNEL_MAX_S` (default 0.8) and its words all from a small per-language list ("haan", "hmm", "achha", "ok", "right", "yes", "ஆமா", "হ্যাঁ"…). The Agent resumes from the start of the sentence it was in, after the same free-floor gap as ticket 34.
  - **Stop request:** "stop", "ruko", "bas", "rehne do", "thank you", "got it", "chup" and their equivalents in each supported language, or "CoCall, stop". The Agent stops for good, with no apology.
  - **New Invocation** (the Wake Phrase): the Agent stops and answers the new question.
  - **Anything else:** real speech means the floor has moved on. The Agent stops for good, quietly, with no "sorry, go ahead".
- **Stopping for good.** Send `stop`, close the Bulbul stream (it has no cancel) and take the warm spare, and cancel generation. The Transcript stores only what was heard (ticket 34) plus a trailing "—" so a reader can see it was cut off.
- **No talking back.** After a stop the Agent doesn't speak again until it is invoked again. A stopped answer isn't posted in chat either: the people in the room chose to move on.
- **Mute.** Muting from the Panel (ticket 36) is a stop, plus refusing new voice Invocations until unmuted.

## Acceptance

- [ ] Fixture tests drive the state machine (playing → ducked → paused → resumed or stopped) from recorded speech: a backchannel resumes, a cough doesn't pause, real speech stops, "ruko" stops, a new Wake Phrase switches questions.
- [ ] On a real call, the time from the interrupter's first voiced frame to the last Agent sample heard is at most about 300 ms (median), measured from the page's `stopped` report against the packet clock.
- [ ] The Agent never resumes after real speech, and never apologises for being interrupted.

## Comments

**2026-12-02, built (the real-call acceptance needs a human, in ticket 37):**
- What's built:
  - `speech.detection`: runs of voice, reported as `SpeechVoiced` at the duck, pause and backchannel marks and when a run that passed the first ends; the pipeline tells them as `VoicedFor` at once, ahead of text still to come.
  - `app/voice/interruptions.py`: the `Interruption` state machine (playing → ducked → paused → resuming or stopped) and the per-language backchannel and stop-request words.
  - `VoiceAnswers`: `hear` routes each participant's signals to the answer being spoken (`_GivingWay`), which sends the page's controls in order, resumes once the floor is free, and stops on anything else. A stop cancels generation, closes the Bulbul stream (its warm spare takes over), posts nothing to chat, and stores what was heard plus "—".
  - The listener hands every signal on, and treats "CoCall, stop" (and "Hey CoCall, ruko"…) as a stop request rather than a question.
  - The page: `resume` goes on from the start of the cut sentence (a rewind of what of it was played), `paused` is reported once silent, and a `stop` with nothing audible is reported at once.
  - Settings: `VOICE_DUCK_AFTER_MS` (80), `VOICE_PAUSE_AFTER_MS` (200), `VOICE_BACKCHANNEL_MAX_S` (0.8).
- Tests:
  - `tests/voice/test_interruptions.py`: the state machine fed by the real detector over synthetic speech: a cough only ducks, a backchannel resumes, "ruko"/"बस"/"thank you"/"நிறுத்து" stop, a new Wake Phrase stops, real speech stops before its text arrives, and the pause lands within one frame of the mark. Plus the word lists.
  - `tests/voice/test_answering_interruptions.py`: through `VoiceAnswers` and `VoicePages` with a page that holds its audio: resume after a backchannel, stop for good, the floor never coming back, no decision in time, nothing done before the Agent makes a sound, and the log line.
  - `tests/voice/test_page_worklet.py`: the page's AudioWorklet itself, run under Node: pause, rewind on resume, duck, stop and their reports.
  - `tests/api/test_spoken_answers.py`: through the whole app, Ravi speaks over the Agent through Recall's audio; the page gets duck, pause, stop, and the Transcript holds "Delivery is—".
- Worth knowing for ticket 37:
  - webrtcvad hears about 90 ms past the end of a sound, so a run is that much longer than what was said: an 80 ms knock reads as a 150 ms run, and a 120 ms one already passes the 200 ms pause mark. Tune `VOICE_PAUSE_AFTER_MS` on real calls with this in mind.
  - Latency is logged per interruption: "N ms of voice, then silent M ms after the page was told". The interrupter-to-silence figure is about N + M plus Recall's audio delivery delay, which the backend can't see.
  - The ticket's "real speech" and "stop request" outcomes do the same thing (stop quietly); the log names which.
  - With several people talking over it, the Agent resumes only if every one of them only backchannelled.
- Needs a human: the acceptance on a real call (≤ ~300 ms median to silence; no resume after real speech; no apology), and a native speaker's look at the word lists in `interruptions.py`.

**2026-12-23, amended (usage-path review):** a run of voice past `VOICE_BACKCHANNEL_MAX_S` no longer stops the Agent before its text arrives. It stays paused, and the words decide: a bark or a door lets it resume, speech still stops it, and 4 s without a decision still stops it.
