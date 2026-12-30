"use client";

import { MessageSquareIcon, MessageSquareOffIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { MuteCard } from "@/components/panel/MuteCard";
import { useFeed } from "@/hooks/useMeetingFeed";
import { getChatAnswers, muteChatAnswers } from "@/lib/api";
import { keepReading, type ReportRead } from "@/lib/reading";

/**
 * CoCall's answers in meeting chat, live (security review F5): whether it answers `@CoCall`,
 * and a Mute button for the Owner and Delegates, for when someone in the call misuses it.
 */
export function ChatAnswersCard({ meetingId, report }: { meetingId: string; report: ReportRead }) {
  const changes = useFeed((feed) => feed.changes.chat);
  const [muted, setMuted] = useState<boolean | null>(null);

  const reads = useRef(0);
  useEffect(() => {
    reads.current += 1;
    const reading = keepReading({
      source: "chat-answers",
      read: () => getChatAnswers(meetingId),
      onRead: (answers) => setMuted(answers.muted),
      report,
    });
    return () => {
      reading.stop();
      // The card goes when the call ends; its failure mustn't stay behind on the page.
      report("chat-answers", null);
    };
  }, [meetingId, report, changes]);

  async function toggle() {
    const before = reads.current;
    const reply = await muteChatAnswers(meetingId, !muted);
    if (before === reads.current) setMuted(reply.muted);
  }

  return (
    <MuteCard
      title="Chat answers"
      id="chat-answers-heading"
      what="chat answers"
      muted={muted}
      icon={MessageSquareIcon}
      mutedIcon={MessageSquareOffIcon}
      label={muted === null ? "Checking…" : muted ? "Muted" : "Answering"}
      detail={
        muted
          ? "CoCall ignores @CoCall in the meeting chat until you unmute it. It still transcribes."
          : "Anyone in the call can type @CoCall and a question. Offensive requests and commitments for your team are declined."
      }
      onToggle={toggle}
    />
  );
}
