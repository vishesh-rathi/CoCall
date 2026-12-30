# Voice in the Panel: switch, mute, and what the Agent said

Status: ready-for-human
Layer: L4
Blocked by: 31, 34

## What

- The voice switch on the join form (ticket 31) is described in a line: "Lets anyone in the call ask CoCall aloud. Answers use only the Transcript and Shareable Materials."
- On a meeting with voice on, the meeting page shows the Agent's voice state (Idle, Listening, Speaking, Muted) live, over the existing websocket as a `voice` message.
- **Mute.** The Owner and Delegates have a Mute / Unmute voice button (`POST /api/meetings/{id}/voice/mute`, `can_view`). Mute takes effect at once (ticket 35), and the page's state line says "Voice paused by the host's team". A muted Agent still transcribes, and still answers `@CoCall` in chat.
- The Agent's spoken Utterances (ticket 34) are styled as the Agent's in the live Transcript, and marked "(interrupted)" when they were cut off.
- Matches the existing Panel look: no placeholder copy, every state reads as finished.

## Acceptance

- [ ] Component tests: the switch is on by default; the mute button flips its state and is disabled while the request is in flight; the voice state renders for each value.
- [ ] Mute during a spoken answer silences it within about 300 ms on a real call.

## Comments

**2026-12-02, built (the real-call check needs a human, in ticket 37):**
- What's built:
  - The join switch reads "Lets anyone in the call ask CoCall aloud. Answers use only the Transcript and Shareable Materials." (still on by default).
  - `POST /api/meetings/{id}/voice/mute` (`{"muted": bool}`, Owner or Delegate; 409 without voice) returns `{state, muted}`. Muting stops the answer being spoken at once (ticket 35's stop), shows "Voice paused by the host's team" on the tile, skips the chime, and drops spoken Invocations until unmuted. Transcription and `@CoCall` in chat carry on.
  - The live websocket sends `{"type": "voice", "state": …}` right after `subscribed` and on every change, for meetings with voice.
  - Panel: a Voice card at the top of the side column while the meeting is live: the state (Ready, Listening, Thinking, Speaking, Muted, each with one line on what it means) and a Mute voice / Unmute voice button, disabled while the request is in flight. The Agent's cut-off lines (text ending "—") show "(interrupted)".
- Tests: `components/VoiceCard.test.tsx` (each state, mute and unmute, disabled in flight, a failure), `components/MeetingDetail.test.tsx` (the state live from the websocket, muting, no card once over, the "(interrupted)" mark), `tests/api/test_voice.py` (mute and unmute seen live by the Panel and the page, a page connecting while muted, Delegates can and strangers can't, no voice → 409), `tests/voice/test_answering_interruptions.py` (mute mid-answer, mute while thinking, questions ignored while muted).
- Checked by eye in both themes at 2000×1130 on a throwaway route rendering the card's five states and an interrupted Agent line.
- Deviation: mute is held in the backend process, like the page's state, so a restart unmutes. Fine for one process; it moves to the meeting row if the backend ever runs more than one.
- Needs a human: muting during a spoken answer on a real call goes quiet within ~300 ms.

**2026-12-05, amended (spec review P-L4-6):**
- The join switch's line follows ADR 0015's amendment of 03-Dec-2026, where the spoken Agent takes part as a colleague. It reads: "Anyone can talk to CoCall by saying “Hey CoCall”. It answers, recaps and gives its view, and never reveals Internal Materials. It's an AI and can be wrong, and tells the call so." That replaces the line quoted above.
- The VoiceCard says talking over CoCall "pauses or stops it", since a backchannel lets it resume (ticket 35).
- It also says Mute stops voice only; chat answers have their own Mute, in the Chat answers card (security review F5).
