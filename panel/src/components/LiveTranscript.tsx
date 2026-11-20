"use client";

import { useEffect, useRef, useState } from "react";

import { getTranscript, type LiveMessage, liveTranscriptUrl, type Utterance } from "@/lib/api";
import { mergeUtterances } from "@/lib/transcript";

const POLICY_VIOLATION = 1008;
const DEFAULT_RECONNECT_DELAY_MS = 1000;
const FOLLOW_THRESHOLD_PX = 120;

type Props = {
  meetingId: string;
  onError: (error: unknown) => void;
  reconnectDelayMs?: number;
};

export function LiveTranscript({ meetingId, onError, reconnectDelayMs }: Props) {
  const { utterances, refused } = useLiveTranscript(meetingId, onError, reconnectDelayMs);
  const end = useFollowLatest(utterances);

  if (refused) return <p className="muted">You can&apos;t see this meeting&apos;s Transcript.</p>;
  return (
    <section className="transcript" aria-label="Transcript">
      {utterances.length === 0 ? (
        <p className="muted">Nothing said yet.</p>
      ) : (
        <ol className="utterances">
          {utterances.map((utterance) => (
            <li key={utterance.id} className="utterance">
              <div className="utterance-meta">
                <span className="speaker">{utterance.speaker}</span>
                <time dateTime={utterance.started_at}>
                  {new Date(utterance.started_at).toLocaleTimeString()}
                </time>
              </div>
              <p data-testid="utterance-text">{utterance.text}</p>
            </li>
          ))}
        </ol>
      )}
      <div ref={end} />
    </section>
  );
}

/**
 * Subscribe, then fetch: once the websocket says `subscribed`, nothing said from then on can be
 * missed, so the stored Transcript fetched after it fills everything before. Every reconnect
 * does the same, which also recovers anything missed while disconnected.
 */
function useLiveTranscript(
  meetingId: string,
  onError: (error: unknown) => void,
  reconnectDelayMs = DEFAULT_RECONNECT_DELAY_MS,
) {
  const [utterances, setUtterances] = useState<Utterance[]>([]);
  const [refused, setRefused] = useState(false);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const add = (incoming: Utterance[]) => {
      if (!stopped) setUtterances((current) => mergeUtterances(current, incoming));
    };

    function connect() {
      socket = new WebSocket(liveTranscriptUrl(meetingId));
      socket.onmessage = (event: MessageEvent<string>) => {
        const message = JSON.parse(event.data) as LiveMessage;
        if (message.type === "subscribed") {
          getTranscript(meetingId).then((transcript) => add(transcript.utterances), onError);
        } else {
          add([message.utterance]);
        }
      };
      socket.onclose = (event: CloseEvent) => {
        if (stopped) return;
        if (event.code === POLICY_VIOLATION) setRefused(true);
        else retry = setTimeout(connect, reconnectDelayMs);
      };
    }

    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      socket?.close();
    };
  }, [meetingId, onError, reconnectDelayMs]);

  return { utterances, refused };
}

/** Keeps the newest Utterance in view, unless the reader has scrolled up to read back. */
function useFollowLatest(utterances: Utterance[]) {
  const end = useRef<HTMLDivElement>(null);
  const following = useRef(true);

  useEffect(() => {
    const onScroll = () => {
      const bottom = window.innerHeight + window.scrollY;
      following.current = bottom >= document.body.scrollHeight - FOLLOW_THRESHOLD_PX;
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    if (following.current) end.current?.scrollIntoView?.({ block: "end" });
  }, [utterances]);

  return end;
}
