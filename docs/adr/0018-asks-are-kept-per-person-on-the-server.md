# Asks are kept per person on the server, as a conversation

Ticket 14 asked only that each Ask's answer show under its question "for that browser session". We went further: each person's Asks in a meeting are stored, with CoCall's answers and what they rest on, so that:

- **follow-ups make sense.** "And for Pro?" needs the earlier turns. The model sees the last 8 (`MAX_FOLLOW_UP_TURNS`); older ones only stay on screen.
- **the conversation survives a reload** or a second tab, which a call that runs an hour makes likely.

What is stored, per meeting and person: the question, the answer, whether it was found, the Materials and passages (with their text) it cites, and the web pages it rests on.

## Who sees it, and how it goes

- **Private to the one who asked.** Nobody else reads a conversation, the Owner included. Delegates have their own.
- **Clear** (`DELETE /meetings/{id}/asks`) deletes the person's conversation at once; the next question starts afresh.
- **A Material moved to the Trash** leaves every conversation at once: its citations are hidden as it goes, not when it is purged (ADR 0014).
- **A Material purged** has its passages removed from every kept answer (`AskRepository.forget_material`), and an answer that cited it is marked `drew_on_removed`: it stays readable in the Panel but is never sent to the model again as history. The same holds while a cited Material is in the Trash. Its text may still restate what the Material said, and the Material was taken away.
- **A meeting purged**, or a user removed, takes their Asks with it by foreign-key cascade.

## Consequences

- Purging has one more thing to clean, and does (the last three points above).
- Asks are limited per person per meeting a minute and per person an hour across meetings, so keeping them adds nothing to what a person can spend (security review F2).
- The passages kept with an answer are copies of Material text. They are kept only as long as the Material is, and are seen only by the person who asked.
