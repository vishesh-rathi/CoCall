import { z } from "zod";

import { meetingPath, request } from "@/lib/api/http";

/** What the Agent's voice is doing in the call (ADR 0015); only meetings with voice have one. */
export const VoiceStateSchema = z.enum(["idle", "listening", "thinking", "speaking", "muted"]);

const VoiceSchema = z.object({ state: VoiceStateSchema, muted: z.boolean() });

export type VoiceState = z.infer<typeof VoiceStateSchema>;

/** Owner or Delegate: mute stops the Agent speaking now, and it ignores spoken questions. */
export const muteVoice = (id: string, muted: boolean) =>
  request(VoiceSchema, "POST", `${meetingPath(id)}/voice/mute`, { muted });
