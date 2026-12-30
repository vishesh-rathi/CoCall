import { z } from "zod";

import { meetingPath, request } from "@/lib/api/http";

/** A retrieved passage of a Material, and the words in it a Finding rests on. */
const MaterialCitationSchema = z.object({
  kind: z.literal("material"),
  /** Null once the Material is gone. */
  material_id: z.string().nullable(),
  filename: z.string(),
  /** "page 412", "slide 3", "sheet Q3", or "" for a whole file. */
  location: z.string(),
  passage: z.string(),
  quote: z.string(),
});

/** A page of a Trusted Source, and the words on it a Finding rests on. */
const WebCitationSchema = z.object({
  kind: z.literal("web"),
  url: z.string(),
  domain: z.string(),
  title: z.string(),
  quote: z.string(),
  /** The date the page gives, when it gives one. */
  published: z.string().nullable(),
  trust_reason: z.string(),
});

/** What one Source says of a Claim; Unverifiable Findings never reach the Panel. */
const FindingSchema = z.object({
  source: z.enum(["materials", "web"]),
  outcome: z.enum(["supported", "contradicted"]),
  citation: z.discriminatedUnion("kind", [MaterialCitationSchema, WebCitationSchema]).nullable(),
  correction: z.string().nullable(),
});

/**
 * The Verifier's outcome for one Claim in an Utterance, computed from its Findings. "conflicting"
 * is Conflicting Sources: a Material and a Trusted Source disagree, so it's never a Correction.
 */
export const VerdictSchema = z.object({
  id: z.number().int(),
  utterance_id: z.number().int(),
  claim: z.string(),
  outcome: z.enum(["contradicted", "supported", "conflicting"]),
  /** Set only when contradicted. */
  correction: z.string().nullable(),
  findings: z.array(FindingSchema),
});

export type Verdict = z.infer<typeof VerdictSchema>;
export type Finding = z.infer<typeof FindingSchema>;
export type MaterialCitation = z.infer<typeof MaterialCitationSchema>;
export type WebCitation = z.infer<typeof WebCitationSchema>;

export const listVerdicts = (id: string) =>
  request(z.array(VerdictSchema), "GET", `${meetingPath(id)}/verdicts`);
