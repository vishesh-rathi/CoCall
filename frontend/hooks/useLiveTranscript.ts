"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  type Artifact,
  getTranscript,
  listVerdicts,
  type LiveMessage,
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

/**
 * Subscribe, then fetch: once the websocket says `subscribed`, nothing said from then on can be
 * missed, so the stored Transcript fetched after it fills everything before. Every reconnect
 * does the same, which also recovers anything missed while disconnected. Verdicts are caught up
 * the same way; one may arrive before its Utterance and is kept until that Utterance shows.
 * Each subscription and Material removal or restoration refreshes the dependent lists.
 *
 * Where the websocket can't connect (some company networks block them), the stored record is
 * read over HTTP instead, and again now and then while the meeting is `active`.
 */
export function useLiveTranscript(
  meetingId: string,
  active: boolean,
  report: ReportRead,
  onRefused: (value: true) => void,
) {
  const [utterances, setUtterances] = useState<Utterance[]>([]);
  const [verdicts, setVerdicts] = useState<Verdict[]>([]);
  const [loaded, setLoaded] = useState(false);
  /** Whether the Verdicts stored before this page opened are in: anything after is news. */
  const [verdictsLoaded, setVerdictsLoaded] = useState(false);
  /** The websocket is down and being reconnected: what's said shows late. */
  const [reconnecting, setReconnecting] = useState(false);
  const [chatRevision, setChatRevision] = useState(0);
  const [artifactRevision, setArtifactRevision] = useState(0);
  const voiceRevision = useRef(0);
  /** What the Agent's voice is doing; null for a meeting without voice, or until told. */
  const [voice, setVoice] = useState<VoiceState | null>(null);
  const [artifacts, setArtifacts] = useState<Record<string, Artifact>>({});
  const [sourceRevision, setSourceRevision] = useState(0);
  const subscribed = useRef(false);
  const transcriptReading = useRef<Reading | null>(null);
  const verdictsReading = useRef<Reading | null>(null);
  const stillOn = useRef(active);
  useEffect(() => {
    stillOn.current = active;
  });

  // A snapshot replaces withdrawn Verdicts, but live updates since the request win.
  const duringRead = useRef<Verdict[]>([]);
  const refreshSources = useCallback(() => {
    setSourceRevision((revision) => revision + 1);
    setArtifactRevision((revision) => revision + 1);
    const pushed: Verdict[] = [];
    duringRead.current = pushed;
    verdictsReading.current?.stop();
    verdictsReading.current = keepReading({
      source: "verdicts",
      read: () => listVerdicts(meetingId),
      onRead: (snapshot) => {
        setVerdicts((current) => keepUnchanged(current, mergeVerdicts(snapshot, pushed)));
        setVerdictsLoaded(true);
      },
      report,
    });
  }, [meetingId, report]);

  const catchUp = useCallback(() => {
    setChatRevision((revision) => revision + 1);
    setArtifacts({});
    transcriptReading.current?.stop();
    transcriptReading.current = keepReading({
      source: "transcript",
      read: () => getTranscript(meetingId),
      onRead: (transcript) => {
        setUtterances((current) => mergeUtterances(current, transcript.utterances));
        setLoaded(true);
      },
      report,
    });
    refreshSources();
  }, [meetingId, report, refreshSources]);

  const onSourcesChanged = useCallback(() => {
    // A connected Panel receives its own changes over the websocket too.
    if (!subscribed.current) refreshSources();
  }, [refreshSources]);

  useEffect(() => {
    function onMessage(message: LiveMessage) {
      if (message.type === "subscribed") {
        subscribed.current = true;
        setReconnecting(false);
        catchUp();
      } else if (message.type === "materials_changed") {
        refreshSources();
      } else if (message.type === "artifacts_changed") {
        setArtifacts({});
        setArtifactRevision((revision) => revision + 1);
      } else if (message.type === "chat_changed") {
        setChatRevision((revision) => revision + 1);
      } else if (message.type === "utterance") {
        setUtterances((current) => mergeUtterances(current, [message.utterance]));
      } else if (message.type === "voice") {
        voiceRevision.current += 1;
        setVoice(message.state);
      } else if (message.type === "artifact") {
        const pushed = message.artifact;
        setArtifacts((current) => {
          const known = current[pushed.id];
          return { ...current, [pushed.id]: known ? newer(known, pushed) : pushed };
        });
      } else if (message.type === "verdict") {
        duringRead.current.push(message.verdict);
        setVerdicts((current) => mergeVerdicts(current, [message.verdict]));
      }
    }

    const disconnect = keepLive(meetingId, {
      onMessage,
      onDown: () => {
        subscribed.current = false;
        setReconnecting(true);
        if (transcriptReading.current === null) catchUp();
      },
      onRefused: () => onRefused(true),
      onSignedOut: () => report("session", new SignedOutError()),
    });
    const poll = setInterval(() => {
      if (subscribed.current) return;
      const reading = transcriptReading.current;
      // One under way or failing goes on by itself.
      if (reading === null || (stillOn.current && reading.state() === "read")) catchUp();
    }, POLL_WHILE_DOWN_MS);

    return () => {
      disconnect();
      clearInterval(poll);
      subscribed.current = false;
      transcriptReading.current?.stop();
      transcriptReading.current = null;
      verdictsReading.current?.stop();
    };
  }, [meetingId, report, onRefused, catchUp, refreshSources]);

  return {
    utterances,
    verdicts,
    loaded,
    verdictsLoaded,
    reconnecting,
    onSourcesChanged,
    sourceRevision,
    chatRevision,
    artifactRevision,
    voiceRevision,
    voice,
    setVoice,
    artifacts,
  };
}
