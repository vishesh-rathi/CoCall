"use client";

import { useUser } from "@clerk/nextjs";
import { useCallback, useEffect, useRef, useState } from "react";

import { useApiErrors } from "@/hooks/useApiErrors";
import { useFeed } from "@/hooks/useMeetingFeed";
import { ApiError, type AskTurn, clearAsks, listAsks, messageOf, SignedOutError } from "@/lib/api";
import { keepReading } from "@/lib/reading";
import { markAskSeen, sendAsk, type SentAsk, unseenAsks } from "@/lib/sentAsks";

/** A question on screen: answered (and kept by the backend), awaiting its answer, or failed. */
export type ChatTurn =
  | { key: string; question: string; state: "answered"; turn: AskTurn }
  | { key: string; question: string; state: "pending" }
  | { key: string; question: string; state: "failed"; error: string };

const answered = (turn: AskTurn): ChatTurn => ({
  key: `ask-${turn.id}`,
  question: turn.question,
  state: "answered",
  turn,
});

const waiting = ({ key, question }: SentAsk): ChatTurn => ({ key, question, state: "pending" });

/**
 * The signed-in person's Ask conversation in a meeting. `turns` is null until the conversation
 * kept so far has loaded. One question is answered at a time, so each follow-up is read against
 * every earlier answer. A failed question stays on screen to retry; the backend keeps only
 * answered ones. A question left unanswered on an earlier visit comes back with how it went.
 */
export function useAskConversation(meetingId: string) {
  /** An answer kept may cite a Material since removed or restored. */
  const materialChanges = useFeed((feed) => feed.changes.materials);
  const [turns, setTurns] = useState<ChatTurn[] | null>(null);
  const { error: loadError, setError: setLoadError, handleError, reportRead } = useApiErrors();
  const [loads, setLoads] = useState(0);
  const { user } = useUser();
  const personId = useRef(user?.id);
  useEffect(() => {
    personId.current = user?.id;
  });
  /** Whether questions left unanswered on an earlier visit are back on screen. */
  const resumed = useRef(false);
  const onPage = useRef(false);
  useEffect(() => {
    onPage.current = true;
    return () => {
      onPage.current = false;
    };
  }, []);
  const edits = useRef(0);
  const refreshed = useRef(new Map<number, AskTurn>());

  const settle = useCallback((key: string, settled: ChatTurn) => {
    setTurns(
      (current) =>
        current
          // An answer saved just before a read shows in both.
          ?.filter((turn) => turn.key !== settled.key || turn.key === key)
          .map((turn) => (turn.key === key ? settled : turn)) ?? null,
    );
  }, []);

  /** Shows how a question went once known, unless its asker has left by then. */
  const follow = useCallback(
    async (asked: SentAsk) => {
      const { key, question } = asked;
      const before = refreshed.current;
      let cleared = false;
      try {
        const turn = await asked.reply;
        if (!onPage.current) return;
        edits.current += 1;
        settle(key, answered(refreshed.current.get(turn.id) ?? turn));
      } catch (failure) {
        if (!onPage.current) return;
        if (failure instanceof SignedOutError) handleError(failure);
        cleared = failure instanceof ApiError && failure.status === 409;
        settle(key, { key, question, state: "failed", error: messageOf(failure) });
      }
      markAskSeen(asked);
      if (cleared || before !== refreshed.current) setLoads((count) => count + 1);
    },
    [handleError, settle],
  );

  useEffect(() => {
    const at = edits.current;
    const reading = keepReading({
      source: "asks",
      read: () => listAsks(meetingId),
      report: reportRead,
      onRead: (kept) => {
        if (edits.current !== at) {
          // A save or clear overtook this snapshot. Read again after the write.
          setLoads((count) => count + 1);
          return;
        }
        // A source refresh must not discard a pending question or a failed one to retry.
        const latest = new Map(kept.map((turn) => [turn.id, turn]));
        refreshed.current = latest;
        const left = resumed.current ? [] : unseenAsks(personId.current, meetingId);
        resumed.current = true;
        setTurns((current) => {
          if (!current) return [...kept.map(answered), ...left.map(waiting)];
          if (!current.some((item) => item.state === "pending")) {
            return [...kept.map(answered), ...current.filter((item) => item.state === "failed")];
          }
          // A GET can include a pending POST before we know its server id.
          // Update existing citations now and reconcile that POST when it settles.
          return current.map((item) => {
            if (item.state !== "answered") return item;
            const updated = latest.get(item.turn.id);
            return updated ? answered(updated) : item;
          });
        });
        for (const asked of left) void follow(asked);
      },
    });
    return reading.stop;
  }, [meetingId, reportRead, follow, loads, materialChanges]);

  function send(question: string) {
    const asked = sendAsk(personId.current, meetingId, question);
    setTurns((current) => [...(current ?? []), waiting(asked)]);
    void follow(asked);
  }

  function dismiss(key: string) {
    setTurns((current) => current?.filter((turn) => turn.key !== key) ?? null);
  }

  function retry(key: string) {
    const failed = turns?.find((turn) => turn.key === key);
    if (!failed || failed.state !== "failed") return;
    // A retried question moves to the end, so it's answered after everything before it.
    dismiss(key);
    send(failed.question);
  }

  /** Whether it was cleared, not signed out; throws if the backend couldn't, leaving it as it was. */
  async function clear(): Promise<boolean> {
    try {
      await clearAsks(meetingId);
    } catch (failure) {
      if (!(failure instanceof SignedOutError)) throw failure;
      handleError(failure);
      return false;
    }
    edits.current += 1;
    refreshed.current.clear();
    setTurns([]);
    return true;
  }

  function reload() {
    setLoadError(null);
    setLoads((count) => count + 1);
  }

  return {
    turns,
    loadError,
    pending: turns?.some((turn) => turn.state === "pending") ?? false,
    send,
    retry,
    dismiss,
    clear,
    reload,
  };
}
