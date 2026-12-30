"use client";

import { MicIcon, MicOffIcon } from "lucide-react";

import { AiNote } from "@/components/common/AiNote";
import { MuteCard } from "@/components/panel/MuteCard";
import { muteVoice, type VoiceState } from "@/lib/api";

const SHOWN: Record<VoiceState, { label: string; detail: string; dot: string }> = {
  idle: {
    label: "Ready",
    detail: "Anyone in the call can say “Hey CoCall” and ask.",
    dot: "bg-success",
  },
  listening: {
    label: "Listening",
    detail: "Someone said “Hey CoCall”. Waiting for their question.",
    dot: "bg-success animate-blink",
  },
  thinking: {
    label: "Thinking",
    detail: "Working out a reply. Internal Materials are never used aloud.",
    dot: "bg-warning animate-blink",
  },
  speaking: {
    label: "Speaking",
    detail: "Answering aloud. Anyone who talks over CoCall pauses or stops it.",
    dot: "bg-brand animate-blink",
  },
  muted: {
    label: "Muted",
    detail:
      "Voice paused by the host’s team. CoCall still transcribes, and answers @CoCall in chat unless chat answers are muted too.",
    dot: "bg-muted-foreground/60",
  },
};

/**
 * The Agent's voice in the call, live (ticket 36): what it is doing, and a Mute button for the
 * Owner and Delegates. Muting stops it at once.
 */
export function VoiceCard({
  meetingId,
  state,
  onChange,
  revision,
}: {
  meetingId: string;
  state: VoiceState;
  revision: React.RefObject<number>;
  onChange: (state: VoiceState) => void;
}) {
  const muted = state === "muted";

  async function toggle() {
    const before = revision.current;
    const reply = await muteVoice(meetingId, !muted);
    if (revision.current === before) onChange(reply.state);
  }

  return (
    <MuteCard
      title="Voice"
      id="voice-heading"
      what="voice"
      muted={muted}
      icon={MicIcon}
      mutedIcon={MicOffIcon}
      {...SHOWN[state]}
      onToggle={toggle}
    >
      <AiNote>
        Spoken answers are AI-generated and can be wrong. CoCall reminds the call of this after its
        first answer.
      </AiNote>
    </MuteCard>
  );
}
