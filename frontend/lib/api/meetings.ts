import { z } from "zod";

import { meetingPath, NoContent, permanentlyQuery, request } from "@/lib/api/http";

const MeetingStatusSchema = z.enum(["created", "joining", "in_call", "ended", "failed"]);

const PlatformSchema = z.enum(["google_meet", "zoom", "teams"]);

const MeetingSchema = z.object({
  id: z.string(),
  platform: PlatformSchema,
  url: z.string(),
  status: MeetingStatusSchema,
  created_at: z.string(),
  started_at: z.string().nullable(),
  ended_at: z.string().nullable(),
  role: z.enum(["owner", "delegate"]),
  delegates: z.array(z.string()),
  /** Whether the Verifier may also check Claims against Trusted Sources on the web. */
  web_checks: z.boolean(),
  /** Whether anyone in the call may ask the Agent aloud; chosen on joining (ADR 0015). */
  voice: z.boolean(),
  /** The company the call is with, as the Owner named it; never sent in a web search. */
  client_name: z.string().nullable(),
  /** Participants (by `speaker_key`) marked as speaking for the Owner: the Owner's Side. */
  owners_side: z.array(z.string()),
  /** When a meeting in the Trash is purged for good; null for one not in the Trash. */
  purge_at: z.string().nullable(),
  /** False while CoCall is in the call but has received no audio for a while. */
  hearing: z.boolean().default(true),
  /** Why it failed, as a sentence to show. */
  failure_reason: z.string().nullable().default(null),
});

export type MeetingStatus = z.infer<typeof MeetingStatusSchema>;
export type Platform = z.infer<typeof PlatformSchema>;
export type Meeting = z.infer<typeof MeetingSchema>;

export const listMeetings = () => request(z.array(MeetingSchema), "GET", "/api/meetings");
export const joinMeeting = (url: string, voice: boolean, clientName = "") =>
  request(MeetingSchema, "POST", "/api/meetings", { url, voice, client_name: clientName });
export const getMeeting = (id: string) => request(MeetingSchema, "GET", meetingPath(id));
/** Moves the meeting to its Owner's Trash, or purges it at once (from the Trash too). */
export const deleteMeeting = (id: string, permanently = false) =>
  request(NoContent, "DELETE", `${meetingPath(id)}${permanentlyQuery(permanently)}`);
/** The signed-in Owner's meetings in the Trash. */
export const listMeetingTrash = () => request(z.array(MeetingSchema), "GET", "/api/meetings/trash");
export const restoreMeeting = (id: string) =>
  request(MeetingSchema, "POST", `/api/meetings/trash/${encodeURIComponent(id)}/restore`);
/** Owner only. */
export const setWebChecks = (id: string, on: boolean) =>
  request(MeetingSchema, "PATCH", meetingPath(id), { web_checks: on });
/** Owner only; an empty name names no client. */
export const setClientName = (id: string, name: string) =>
  request(MeetingSchema, "PATCH", meetingPath(id), { client_name: name });
/** Mark a participant as speaking for the Owner's side, or unmark them. */
export const setOnOwnersSide = (id: string, speakerKey: string, on: boolean) =>
  request(
    MeetingSchema,
    "PUT",
    `${meetingPath(id)}/owners-side/${encodeURIComponent(speakerKey)}`,
    {
      on,
    },
  );
export const addDelegate = (id: string, email: string) =>
  request(MeetingSchema, "POST", `${meetingPath(id)}/delegates`, { email });
export const removeDelegate = (id: string, email: string) =>
  request(MeetingSchema, "DELETE", `${meetingPath(id)}/delegates/${encodeURIComponent(email)}`);
