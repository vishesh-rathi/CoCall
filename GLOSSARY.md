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
A participant the Owner has granted the same privileges as the Owner for a meeting.
_Avoid_: Co-owner, co-host

**Host**:
The meeting platform's own host role. Grants no privileges in CoCall.

### Surfaces

**Companion Panel**:
The private web view where the Owner and Delegates see the live Transcript and Corrections and can export the Transcript.
_Avoid_: Dashboard, sidebar

**Invocation**:
An explicit request addressed to the Agent by any participant, either through chat or (later) by voice; the only thing that makes the Agent respond in the meeting.
_Avoid_: Trigger, wake (as a noun)

**Ask**:
A private question from the Owner or a Delegate typed in the Companion Panel; may draw on Internal Materials and is answered only in the Panel.
_Avoid_: Private query, side question

**Disclosure Notice**:
The message the Agent always posts in meeting chat on joining, stating that it is transcribing and on whose behalf. It cannot be turned off.
_Avoid_: Consent banner

### The meeting record

**Transcript**:
The single, speaker-attributed record of everything said in a meeting; the shared context every capability reads from and none owns.
_Avoid_: Notes, log, context store

**Utterance**:
One participant's continuous stretch of speech, as recorded in the Transcript with its speaker and time span.
_Avoid_: Segment, line, chunk

**Clean Export**:
A polished, human-readable copy of the Transcript, produced only when the Owner exports it; never used as a Source or as context.
_Avoid_: Clean transcript, summary

### Artifacts

**Artifact**:
A document, spreadsheet, or slide deck the Agent produces from the Transcript and Meeting Materials at the request of the Owner or a Delegate.
_Avoid_: Deliverable, output, asset

### Verification

**Verifier**:
The capability that silently checks Claims made in the meeting against Sources.
_Avoid_: Fact-checker, data verifier (as a separate feature)

**Claim**:
A verifiable statement of fact made by a participant, as opposed to an opinion, plan, or hypothetical.
_Avoid_: Fact, assertion

**Source**:
Something a Claim can be checked against: either Meeting Materials or (later) the open web.
_Avoid_: Reference, knowledge base

**Meeting Materials**:
Files uploaded by the Owner or a Delegate for a specific meeting that serve as a Source.
_Avoid_: Custom data, uploads, documents

**Internal Material**:
Meeting Materials that may inform Corrections and Owner-only answers but are never revealed in the meeting. All uploads are Internal by default.
_Avoid_: Private doc, confidential file

**Shareable Material**:
Meeting Materials the Owner has marked safe to draw on in answers to any participant.
_Avoid_: Public doc

**Verdict**:
The Verifier's outcome for a Claim: Contradicted, Supported, or Unverifiable. Only a high-confidence Contradicted Verdict produces a Correction.
_Avoid_: Result, score

**Correction**:
A cited notice that a Claim conflicts with a Source, delivered only to the Owner and Delegates in the Companion Panel, never to the meeting.
_Avoid_: Fact-check card, alert
