// What a meeting's page knows live: the one owner of its websocket and of everything it brings.

import {
  type Artifact,
  getTranscript,
  listVerdicts,
  type LiveMessage,
  muteVoice,
  SignedOutError,
  type Utterance,
  type Verdict,
  type VoiceState,
} from "@/lib/api";
import { newer } from "@/lib/artifacts";
import { keepLive } from "@/lib/liveSocket";
import { keepReading, type Reading, type ReportRead } from "@/lib/reading";
import { keepUnchanged, mergeUtterances, mergeVerdicts } from "@/lib/transcript";

/** How often a meeting still on is read over HTTP while its websocket is down. */
const POLL_WHILE_DOWN_MS = 10_000;

export type FeedState = {
  utterances: Utterance[];
  verdicts: Verdict[];
  /** Whether the stored Transcript has been read. */
  loaded: boolean;
  /** Whether the Verdicts stored before this page opened are in: anything after is news. */
  verdictsLoaded: boolean;
  /** Told of changes as they happen. Until then, whoever waits for one has to ask. */
  connected: boolean;
  /** The websocket is down and being reconnected: what's said shows late. */
  reconnecting: boolean;
  /** What the Agent's voice is doing; null for a meeting without voice, or until told. */
  voice: VoiceState | null;
  /** Artifacts pushed since their list was last to be read, by id. */
  artifacts: Record<string, Artifact>;
  /** Each counts the times that list, or anything it shows, may have changed: read it again. */
  changes: { materials: number; artifacts: number; chat: number };
};

const NOTHING_YET: FeedState = {
  utterances: [],
  verdicts: [],
  loaded: false,
  verdictsLoaded: false,
  connected: false,
  reconnecting: false,
  voice: null,
  artifacts: {},
  changes: { materials: 0, artifacts: 0, chat: 0 },
};

export type MeetingFeed = {
  /** The same object until something changes, and so is each part of it. */
  state: () => FeedState;
  /** Calls `listener` after each change, until the returned function is called. */
  subscribe: (listener: () => void) => () => void;
  /** Mutes or unmutes the Agent's voice; throws if the backend couldn't. */
  muteVoice: (muted: boolean) => Promise<void>;
  /** A Material was removed or restored here. */
  sourcesChanged: () => void;
};

export type OpenableFeed = MeetingFeed & {
  /** Connects, and stays connected until the returned function is called. */
  open: () => () => void;
  /** Whether the call may still say more. */
  setActive: (active: boolean) => void;
};

type Options = {
  report: ReportRead;
  /** The meeting isn't this person's to see, or no longer. */
  onRefused: () => void;
};

/**
 * Subscribe, then fetch: once the websocket says `subscribed`, nothing said from then on can be
 * missed, so the stored Transcript fetched after it fills everything before. Every reconnect
 * does the same, which also recovers anything missed while disconnected. Verdicts are caught up
 * the same way; one may arrive before its Utterance and is kept until that Utterance shows.
 *
 * Where the websocket can't connect (some company networks block them), the stored record is
 * read over HTTP instead, and again now and then while the meeting is active.
 */
export function createMeetingFeed(meetingId: string, { report, onRefused }: Options): OpenableFeed {
  let current = NOTHING_YET;
  const listeners = new Set<() => void>();
  let active = false;
  let transcriptReading: Reading | null = null;
  let verdictsReading: Reading | null = null;
  /** Verdicts pushed since the read under way began: they win over what it brings. */
  let pushedDuringRead: Verdict[] = [];
  let voicePushes = 0;

  function set(changed: Partial<FeedState>) {
    current = { ...current, ...changed };
    for (const listener of listeners) listener();
  }

  function outdated(...lists: (keyof FeedState["changes"])[]) {
    const changes = { ...current.changes };
    for (const list of lists) changes[list] += 1;
    set({ changes });
  }

  /** What draws on the Materials, read again. A snapshot also drops withdrawn Verdicts. */
  function refreshSources() {
    outdated("materials", "artifacts");
    const pushed: Verdict[] = [];
    pushedDuringRead = pushed;
    verdictsReading?.stop();
    verdictsReading = keepReading({
      source: "verdicts",
      read: () => listVerdicts(meetingId),
      onRead: (snapshot) =>
        set({
          verdicts: keepUnchanged(current.verdicts, mergeVerdicts(snapshot, pushed)),
          verdictsLoaded: true,
        }),
      report,
    });
  }

  function catchUp() {
    outdated("chat");
    set({ artifacts: {} });
    transcriptReading?.stop();
    transcriptReading = keepReading({
      source: "transcript",
      read: () => getTranscript(meetingId),
      onRead: (transcript) =>
        set({
          utterances: mergeUtterances(current.utterances, transcript.utterances),
          loaded: true,
        }),
      report,
    });
    refreshSources();
  }

  function takeArtifact(pushed: Artifact) {
    const known = current.artifacts[pushed.id];
    const latest = known ? newer(known, pushed) : pushed;
    set({ artifacts: { ...current.artifacts, [pushed.id]: latest } });
  }

  function onMessage(message: LiveMessage) {
    switch (message.type) {
      case "subscribed":
        set({ connected: true, reconnecting: false });
        return catchUp();
      case "materials_changed":
        return refreshSources();
      case "artifacts_changed":
        set({ artifacts: {} });
        return outdated("artifacts");
      case "chat_changed":
        return outdated("chat");
      case "utterance":
        return set({ utterances: mergeUtterances(current.utterances, [message.utterance]) });
      case "verdict":
        pushedDuringRead.push(message.verdict);
        return set({ verdicts: mergeVerdicts(current.verdicts, [message.verdict]) });
      case "voice":
        voicePushes += 1;
        return set({ voice: message.state });
      case "artifact":
        return takeArtifact(message.artifact);
    }
  }

  function onDown() {
    set({ connected: false, reconnecting: true });
    if (transcriptReading === null) catchUp();
  }

  function pollWhileDown() {
    if (current.connected) return;
    // One under way or failing goes on by itself.
    const idle = transcriptReading?.state() === "read";
    if (transcriptReading === null || (active && idle)) catchUp();
  }

  function open() {
    const disconnect = keepLive(meetingId, {
      onMessage,
      onDown,
      onRefused,
      onSignedOut: () => report("session", new SignedOutError()),
    });
    const poll = setInterval(pollWhileDown, POLL_WHILE_DOWN_MS);
    return () => {
      disconnect();
      clearInterval(poll);
      transcriptReading?.stop();
      transcriptReading = null;
      verdictsReading?.stop();
      set({ connected: false });
    };
  }

  return {
    state: () => current,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    async muteVoice(muted) {
      const before = voicePushes;
      const reply = await muteVoice(meetingId, muted);
      // Anything pushed meanwhile is newer than the reply.
      if (voicePushes === before) set({ voice: reply.state });
    },
    sourcesChanged() {
      // A connected Panel receives its own changes over the websocket too.
      if (!current.connected) refreshSources();
    },
    setActive(now) {
      active = now;
    },
    open,
  };
}
