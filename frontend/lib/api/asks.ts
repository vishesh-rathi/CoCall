import { z } from "zod";

import { meetingPath, NoContent, request } from "@/lib/api/http";

/** A passage an Ask's answer rests on. */
const AskCitationSchema = z.object({
  material_id: z.string(),
  filename: z.string(),
  /** "page 412", "slide 3", "sheet Q3", or "" for a whole file. */
  location: z.string(),
  passage: z.string(),
});

/** A web page an Ask's answer rests on, when CoCall looked something up. */
const AskWebSourceSchema = z.object({
  title: z.string(),
  url: z.string(),
  /** The site's domain, such as "rbi.org.in". */
  site: z.string(),
  published: z.string().nullable().optional(),
});

const AskTurnSchema = z.object({
  id: z.number().int(),
  question: z.string(),
  /** May hold short Markdown: bold and lists. */
  answer: z.string(),
  /** False when neither the call nor the Materials held the answer. */
  found: z.boolean(),
  /** Whether the answer rests on what was said; null for answers kept before this was. */
  from_transcript: z.boolean().nullable().optional(),
  /** The Materials the answer rests on; null for answers kept before this was. */
  materials: z.array(z.string()).nullable().optional(),
  /** The passages the answer rests on; null for answers kept before this was. */
  citations: z.array(AskCitationSchema).nullable().optional(),
  /** The web pages the answer rests on; null for answers kept before CoCall used the web. */
  web_sources: z.array(AskWebSourceSchema).nullable().optional(),
  asked_at: z.string(),
});

const ConversationSchema = z.object({ asks: z.array(AskTurnSchema) });

export type AskCitation = z.infer<typeof AskCitationSchema>;
export type AskWebSource = z.infer<typeof AskWebSourceSchema>;
/** One question in a person's Ask conversation, with CoCall's answer. */
export type AskTurn = z.infer<typeof AskTurnSchema>;

const asksPath = (id: string) => `${meetingPath(id)}/asks`;

/** The signed-in person's own Ask conversation in the meeting, oldest first. */
export const listAsks = async (id: string) =>
  (await request(ConversationSchema, "GET", asksPath(id))).asks;
/** A private question, read as a follow-up to the conversation so far; answered only here. */
export const ask = (id: string, question: string) =>
  request(AskTurnSchema, "POST", asksPath(id), { question });
/** Forgets the signed-in person's conversation; nobody else's. */
export const clearAsks = (id: string) => request(NoContent, "DELETE", asksPath(id));
