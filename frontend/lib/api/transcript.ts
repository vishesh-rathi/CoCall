import { z } from "zod";

import { ArtifactSchema } from "@/lib/api/artifacts";
import { meetingPath, request } from "@/lib/api/http";
import { VerdictSchema } from "@/lib/api/verdicts";
import { VoiceStateSchema } from "@/lib/api/voice";

const UtteranceSchema = z.object({
  id: z.number().int(),
  speaker: z.string(),
  /** Who said it, from the meeting bridge, whatever name they show. */
  speaker_key: z.string(),
  started_at: z.string(),
  ended_at: z.string(),
  /** Every word in the script of the language spoken, as Saaras transcribes it. */
  text: z.string(),
  /** Every word in Latin script, as Hinglish is typed. */
  code_mixed_text: z.string(),
  language: z.string().nullable(),
  /** Spoken by the Agent itself; absent from payloads sent before the Agent could speak. */
  by_agent: z.boolean().default(false),
});

const TranscriptSchema = z.object({
  meeting_id: z.string(),
  utterances: z.array(UtteranceSchema),
});

/**
 * What the live Transcript websocket sends: `subscribed` first, then each stored Utterance and
 * each Verdict, in any order, the Agent's voice state as it changes, and each Artifact whenever
 * one of its Versions changes status.
 */
const LiveMessageSchema = z.discriminatedUnion("type", [
  z.object({ type: z.literal("subscribed") }),
  /** Sent now and then so a connection that died without closing is noticed. */
  z.object({ type: z.literal("ping") }),
  z.object({ type: z.literal("materials_changed") }),
  z.object({ type: z.literal("chat_changed") }),
  z.object({ type: z.literal("artifacts_changed") }),
  z.object({ type: z.literal("utterance"), utterance: UtteranceSchema }),
  z.object({ type: z.literal("verdict"), verdict: VerdictSchema }),
  z.object({ type: z.literal("voice"), state: VoiceStateSchema }),
  z.object({ type: z.literal("artifact"), artifact: ArtifactSchema }),
]);

export type Utterance = z.infer<typeof UtteranceSchema>;
export type LiveMessage = z.infer<typeof LiveMessageSchema>;
export type Script = "native" | "code_mixed";

export const getTranscript = (id: string) =>
  request(TranscriptSchema, "GET", `${meetingPath(id)}/transcript`);

/** A live websocket message, or null if it isn't one the frontend understands. */
export function parseLiveMessage(data: unknown): LiveMessage | null {
  if (typeof data !== "string") return null;
  try {
    const parsed = LiveMessageSchema.safeParse(JSON.parse(data));
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  }
}

/** Same-origin like every other call, so the session cookie goes with the upgrade (ADR 0009). */
export function liveTranscriptUrl(id: string): string {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}${meetingPath(id)}/transcript/live`;
}
