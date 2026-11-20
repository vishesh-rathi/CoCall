// The backend API, reached same-origin through the /api rewrite (ADR 0007).

export type User = { email: string; name: string };

export type MeetingStatus = "created" | "joining" | "in_call" | "ended" | "failed";

export type Meeting = {
  id: string;
  platform: "google_meet" | "zoom" | "teams";
  url: string;
  status: MeetingStatus;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  role: "owner" | "delegate";
  delegates: string[];
};

export type Utterance = {
  id: number;
  speaker: string;
  started_at: string;
  ended_at: string;
  text: string;
  language: string | null;
};

export type Transcript = { meeting_id: string; utterances: Utterance[] };

/** What the live Transcript websocket sends: `subscribed` first, then each stored Utterance. */
export type LiveMessage = { type: "subscribed" } | { type: "utterance"; utterance: Utterance };

export class SignedOutError extends Error {
  constructor() {
    super("Not signed in");
  }
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export const getMe = () => request<User>("GET", "/api/me");
export const listMeetings = () => request<Meeting[]>("GET", "/api/meetings");
export const joinMeeting = (url: string) => request<Meeting>("POST", "/api/meetings", { url });
export const getMeeting = (id: string) => request<Meeting>("GET", meetingPath(id));
export const deleteMeeting = (id: string) => request<void>("DELETE", meetingPath(id));
export const addDelegate = (id: string, email: string) =>
  request<Meeting>("POST", `${meetingPath(id)}/delegates`, { email });
export const removeDelegate = (id: string, email: string) =>
  request<Meeting>("DELETE", `${meetingPath(id)}/delegates/${encodeURIComponent(email)}`);
export const getTranscript = (id: string) =>
  request<Transcript>("GET", `${meetingPath(id)}/transcript`);
export const signOut = () => request<void>("POST", "/api/auth/sign-out");
export const devSignIn = (email: string, name: string) =>
  request<void>("POST", "/api/auth/dev-sign-in", { email, name });

export const GOOGLE_SIGN_IN_URL = "/api/auth/google/sign-in";

const meetingPath = (id: string) => `/api/meetings/${encodeURIComponent(id)}`;

/** Same-origin like every other call, so the session cookie goes with the upgrade (ADR 0007). */
export function liveTranscriptUrl(id: string): string {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}${meetingPath(id)}/transcript/live`;
}

export type ExportFormat = "markdown" | "docx";
export type CleanExportFile = { blob: Blob; filename: string };

/** The meeting's Clean Export as a file; the backend cleans the stored Transcript on request. */
export async function downloadCleanExport(
  id: string,
  format: ExportFormat,
  translation: boolean,
): Promise<CleanExportFile> {
  const query = new URLSearchParams({ format, translation: String(translation) });
  const response = await fetch(`${meetingPath(id)}/export?${query}`, {
    credentials: "same-origin",
  });
  if (response.status === 401) throw new SignedOutError();
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response));
  const filename = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "");
  const fallback = format === "docx" ? "clean-export.docx" : "clean-export.md";
  return { blob: await response.blob(), filename: filename?.[1] ?? fallback };
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? undefined : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 401) throw new SignedOutError();
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response));
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const { detail } = (await response.json()) as { detail?: unknown };
    if (typeof detail === "string") return detail;
  } catch {
    // Not JSON: fall through to a generic message.
  }
  return `Something went wrong (${response.status})`;
}
