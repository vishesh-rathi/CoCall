# CoCall

An AI participant that joins live group calls on any meeting platform to answer when asked, quietly verify what is said, and produce artifacts from the conversation.

## Language

### People and roles

**Agent**:
The CoCall participant present in a meeting.
_Avoid_: Bot (except when referring to the meeting-bridge mechanism), assistant

**Owner**:
The person whose CoCall account sent the Agent to a meeting; holds all privileged access for that meeting, regardless of their role on the meeting platform.
_Avoid_: Admin, host, organizer

**Delegate**:
Someone with the same privileges as the Owner for a meeting: granted by the Owner, or a colleague who sent the Agent to a call it was already in. The Owner can remove them.
_Avoid_: Co-owner, co-host

**Owner's Side**:
The Owner, the Delegates, and any participant the Owner marks as speaking for them. Only their lines and Shareable Materials can back a figure the Agent commits to. Grants no access to the Panel.
_Avoid_: Host team, our side, internal participants

**Host**:
The meeting platform's own host role. Grants no privileges in CoCall.

### Surfaces

**Companion Panel**:
The private web view where the Owner and Delegates see the live Transcript and Corrections and can export the Transcript.
_Avoid_: Dashboard, sidebar

**Invocation**:
An explicit request addressed to the Agent by any participant, in chat (starting with `@CoCall`, or a greeting and then `@CoCall`) or aloud (starting with the Wake Phrase); the only thing that makes the Agent respond in the meeting. Answered in kind: in chat or aloud.

**Wake Phrase**:
"Hey CoCall" or "CoCall" said to the Agent at the start of a sentence, in any language; the only thing that makes the Agent answer aloud. Matched in the transcribed text, whichever script it was written in. Saying the name about the Agent ("CoCall is great") is not the Wake Phrase.
_Avoid_: Wake word, hotword, trigger

**Interruption**:
Anyone in the call speaking while the Agent is speaking. A short backchannel ("haan", "hmm", "right") only pauses the Agent; anything longer stops its answer for good. Noise, a sound with no words in it, is not an Interruption: it pauses the Agent at most.
_Avoid_: Barge-in (outside code comments)
_Avoid_: Trigger, wake (as a noun)

**Ask**:
A private question from the Owner or a Delegate typed in the Companion Panel; may draw on Internal Materials and is answered only in the Panel.
_Avoid_: Private query, side question

**Disclosure Notice**:
The message the Agent always posts in meeting chat on joining, stating that it is transcribing and on whose behalf and, when voice is on, how to ask it aloud. It cannot be turned off.
_Avoid_: Consent banner

### The meeting record

**Transcript**:
The single, speaker-attributed record of everything said in a meeting, the Agent's spoken answers included (as much of each as was actually heard); the shared context every capability reads from and none owns.
_Avoid_: Notes, log, context store

**Utterance**:
One participant's continuous stretch of speech, as recorded in the Transcript with its speaker and time span. It ends only when they pause: for about two seconds, or, once it runs past twenty seconds, at a pause between sentences, or, past a minute, at the next gap between words. Never mid-word, so a sentence with pauses or a change of language stays whole.
_Avoid_: Segment, line, chunk

**Native script**:
An Utterance as transcribed (Saaras transcribe mode): every word in the script of the language spoken, English loanwords included ("ये टेस्टिंग के लिए है").

**Code-mixed**:
An Utterance with every word in Latin script, as Hinglish is typed ("Ye testing ke liye hai"), romanized from its native script. The Panel shows either; a Meeting Transcription includes either or both.
_Avoid_: Romanized, transliterated (in the Panel)

**Meeting Transcription**:
The document an Owner or Delegate downloads (PDF, DOCX or Markdown): the meeting's details, then each Utterance with its speaker and time, made readable by removing fillers and false starts, optionally with an English translation. Produced on request, never stored, never used as a Source or as context.
_Avoid_: Clean Export, clean transcript, summary

### Artifacts

**Artifact**:
A document, spreadsheet, or slide deck the Agent produces from the Transcript and the Meeting Materials the requester ticks, at the request of the Owner or a Delegate in the Companion Panel. Shared with the Owner and every Delegate of the meeting. Never made from an Invocation: a request in the meeting is refused with a short reason.
_Avoid_: Deliverable, output, asset

**Version**:
One immutable rendering of an Artifact. The first comes from the request; each Revision adds the next (v2, v3…, at most 10). Every Version can be downloaded.
_Avoid_: Draft, copy

**Revision**:
A change request ("shorter pricing section") applied to an Artifact's latest Version, producing a complete new Version from the same sources. It revises CoCall's own Version, never a file edited after download.
_Avoid_: Edit, regenerate

**Column**:
One column the requester defines for a Spreadsheet Artifact: a name, a type (text, number, currency, percentage, date, Yes/No, or Enum with its fixed options) and a description of what it holds. CoCall decides whether the sources fill it or a formula computes it.
_Avoid_: Field, variable

**Deck**:
A slide-deck Artifact: a Title slide, up to 6, 12 or 20 slides (the Length chosen, or the Outline's), and a Sources slide, as an editable PowerPoint file. Each slide is one of a fixed set of layouts, with speaker notes.
_Avoid_: Presentation, PPT (in the Panel)

**Outline**:
A file the requester may upload with a Deck request, saying which slides it has and in what order. An instruction, never a Source: kept with the Artifact, never indexed, and its figures never count as supported.
_Avoid_: Template (that's a Theme, a look, not a structure), layout document

**Theme**:
The look a Deck is laid out in, chosen when it's requested: its slide master, colours and fonts. Every Deck has exactly one, kept for its Revisions. Either a Preset or an Uploaded Theme.
_Avoid_: Template (in the Panel), style, skin

**Preset**:
One of the Themes CoCall ships, made from openly licensed palettes. Boardroom is the default.
_Avoid_: Built-in theme, default theme (Boardroom is the default; the others are Presets too)

**Uploaded Theme**:
A PowerPoint deck or template (`.pptx` or `.potx`) someone uploads to lay their Decks out in, with its own cover and section slides. Theirs alone; removing it keeps the Decks already made in it.
_Avoid_: Custom theme, brand kit

**Unsupported Figure**:
An amount, percentage or date in an Artifact that appears in none of its sources. It is kept but flagged in the file and counted in the Panel, never silently dropped.
_Avoid_: Hallucination (in the Panel)

### Verification

**Verifier**:
The capability that silently checks Claims made in the meeting against Meeting Materials and, for Web-eligible Claims, Trusted Sources on the web.
_Avoid_: Fact-checker, data verifier (as a separate feature)

**Claim**:
A statement a participant presents as fact, whether about the seller's offering, the deal, or the wider world, as opposed to an opinion, question, or hypothetical. A promise or plan counts when it states what is being offered or handed over: what it includes, costs, requires, or when it arrives ("we'll deliver in two weeks"); a bare intention ("I want to give you an assignment") does not. The spotter rewrites each one as a self-contained English sentence.
_Avoid_: Fact, assertion

**Web-eligible Claim**:
A Claim the second decision call judged both public and checkable on the web, with probability of at least 0.9. Only these are ever searched on the web; every other Claim is checked against Meeting Materials only.
_Avoid_: Public claim, general fact

**Source**:
Something a Claim can be checked against: Meeting Materials or a Trusted Source on the web.
_Avoid_: Reference, knowledge base

**Trusted Source**:
A highly reputable, reliable web publisher of the fact in question: the named entity's own site, an official authority (regulator, statistics office, exchange filing), or an established reference or news organisation. Forums, social media, Q&A sites and user-generated pages never count.
_Avoid_: First-party source (a Trusted Source is not limited to the entity's own site)

**Meeting Materials**:
Files uploaded by the Owner or a Delegate for a specific meeting that serve as a Source. Each one is searchable only once it is Indexed.
_Avoid_: Custom data, uploads, documents

**Indexing**:
The state of a Material between upload and being searchable in the knowledge base. Answers and Verdicts ignore an Indexing Material; an Ask that didn't find its answer meanwhile says so.

**Internal Material**:
Meeting Materials that may inform Corrections and Owner-only answers but are never revealed in the meeting. All uploads are Internal by default.
_Avoid_: Private doc, confidential file

**Shareable Material**:
Meeting Materials the Owner has marked safe to draw on in answers to any participant.
_Avoid_: Public doc

**Citation**:
The evidence attached to a Finding. From Meeting Materials: the Material's name, its page, slide or sheet, and the retrieved passage. From the web: the URL, page title, the quoted text found on the fetched page, and the date the page gives for its figure.
_Avoid_: Reference, link

**Finding**:
One Source's outcome for a Claim, with its Citation: Supported, Contradicted, or Unverifiable. A Web-eligible Claim gets one Finding from Meeting Materials and one from the web. One that couldn't be made yet is missing, not Unverifiable.
_Avoid_: Sub-verdict, check result

**Verdict**:
The Verifier's outcome for a Claim, combined from its Findings: Contradicted, Supported, Unverifiable, or Conflicting Sources. Only a high-confidence Contradicted Verdict produces a Correction. A Verdict states how a Claim relates to a Source, never whether it is true.
_Avoid_: Result, score

**Conflicting Sources**:
The Verdict when a Material and a Trusted Source disagree about a Claim. The Panel shows both Citations with a disclaimer that the sources conflict and the Owner should check. It is neither a Correction nor a ✓.
_Avoid_: Disputed, outdated material

**Correction**:
A cited notice that a Claim conflicts with a Source, delivered only to the Owner and Delegates in the Companion Panel, never to the meeting.
_Avoid_: Fact-check card, alert

**Web Lookup**:
A web search that an answer makes for a public fact the call, its Materials and general knowledge don't settle. It happens only in a meeting with Web checks on. The asker is told first ("Let me look that up online"), and the answer names the site it rests on. The query never carries a participant's name or a figure from the call or the Materials.
_Avoid_: Web check (that's the Verifier checking a Claim), browsing

### Deletion

**Trash**:
Where a deleted meeting or Material stays for 7 days, already removed from every answer and search, so the Owner can restore it. After 7 days it is purged for good; "Delete permanently" skips the Trash.
_Avoid_: Archive, soft delete (in the Panel)
