# Voice runs through our own Output Media page, driven by the per-participant pipeline

The Agent speaks through a Recall Output Media webpage that we host. The page opens a websocket to the backend and plays the PCM it is sent. That is all the page does. Everything else happens in the backend, on the per-participant audio it already transcribes (ADR 0005):

- noticing the Wake Phrase
- deciding when a question has ended
- answering
- deciding when the floor is free
- noticing an Interruption

Speech is synthesised by Sarvam `bulbul:v4-flash` over its streaming websocket, as 16 kHz `linear16`, which is the rate Recall's output audio uses. This supersedes the spec's earlier "Recall Output Media through Pipecat".

## Why

- **Per-participant audio beats the mix.** Pipecat, and anything else fed through Output Media, gets only the meeting's mixed audio. Our pipeline already knows who is speaking. So an Interruption is a named participant's voice, never the Agent's own. The Agent's audio isn't in any participant's separate stream: it would only get in through a participant's speakers with echo cancellation off, and acceptance checks for that.
- **One speech-to-text, not two.** The Wake Phrase is found in the same Sarvam text that becomes the Transcript. A second STT inside a voice framework would double the cost and could disagree with the Transcript.
- **Stopping is ours to control.** Recall can only tear down the whole output session (`DELETE .../output_media/`). Its `output_audio` endpoint takes whole mp3 clips with no documented stop. A page that owns its audio buffer can fade out within one audio frame of being told to.
- **The spoken Agent takes part; its boundary is the chat Invocation's.** It comes from the same `answers` engine with `Audience.MEETING`, so its prompt holds only the Transcript and Shareable Materials (ADR 0003, ADR 0010). Corrections, Verdicts, Asks and Internal Materials never reach it. Within that boundary it speaks as a colleague on the host's team, not as a voice for chat answers. It gives its own views when asked, recaps, suggests next steps, uses general knowledge for general matters and makes small talk. Facts about the call, the companies and the deal still come only from what was said and shared. It never commits the host's team to prices, discounts or dates, and never hints that the team holds more than it shared. (Amended 03-Dec-2026, after the first real calls.)

## Consequences

- **Bot size.** A meeting with voice on needs Recall's `web_4_core` bot variant, which costs $0.10 more per bot-hour. A meeting with voice off keeps today's small bot and static camera image.
- **Camera tile.** `automatic_video_output` can't be combined with an Output Media camera, so with voice on the page draws the "Transcribing" tile itself. It also shows whether the Agent is listening or speaking.
- **Public page URL.** Recall's bot must reach the page and its websocket, so they need a public URL (ngrok in development). The page and its websocket accept only a per-meeting voice token, which is refused once the meeting is over.
- **Stopping Sarvam.** Bulbul's websocket has no cancel message. An abandoned answer closes its TTS stream and opens a fresh one, so each meeting with voice on keeps a warm spare.
- **Endpointing.** Sarvam returns text only when we ask for it (`endpointing=manual`). So in a meeting with voice on, speech is also cut at short pauses, and the Wake Phrase can be seen within about half a second of being said. Whether that costs Transcript accuracy is measured (ticket 33).
- **Hosting region.** The bot is in Tokyo, Sarvam is in India and the backend's region is still open. Latency is measured from India before it is chosen (ticket 37).

- When more than one person has a question open at once, each spoken answer opens with its asker's first name, and every answer that ends up in chat says whom it is to. A display name is whatever a guest typed, so only plain words of it are said, and none that name a device or a room (`voice.names`).
- An answer stopped by someone else's question is posted whole in chat, since its asker still wants it. Whether speech over the Agent was a question is only known once it ends, so the answer waits up to 30 s for that person's Invocation. A stop request, a mute, ordinary talk with no question after it, and the asker's own next question post nothing.

- **A name with no pause after it is judged, not ignored.** (Added 24-Dec-2026.) The rule was that a bare "CoCall" wakes the Agent only with a pause written after it, so that "CoCall is great" doesn't. Saaras often leaves that comma out, so real questions were missed. A decision model now reads such a sentence once it is over: 30 of 31 calls and none of 32 mentions passed in `backend/evals/addressing`, in about 0.4 s. If it fails, only what is written as a question is answered.
- **The answer is written while its question is judged.** (Added 24-Dec-2026.) A question moderation declines may now cost one model call; everyone else hears the answer sooner. Nothing is said or looked up before the question is allowed.

## Considered options

- **Recall Output Media through Pipecat**, the original spec: rejected for the reasons above. It would rebuild speech detection, STT and Interruption handling on mixed audio, beside a pipeline that already does them better.
- **Recall's hosted `output_media.audio` agents** (OpenAI, ElevenLabs, Deepgram and others): rejected. None speaks through Sarvam, and none can be held to the meeting audience's Materials boundary.
- **Recall `output_audio` mp3 clips**: rejected. They aren't streamed, stopping them isn't documented, and Recall itself points to Output Media for conversation.
