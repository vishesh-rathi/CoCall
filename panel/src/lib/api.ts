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
export const signOut = () => request<void>("POST", "/api/auth/sign-out");
export const devSignIn = (email: string, name: string) =>
  request<void>("POST", "/api/auth/dev-sign-in", { email, name });

export const GOOGLE_SIGN_IN_URL = "/api/auth/google/sign-in";

const meetingPath = (id: string) => `/api/meetings/${encodeURIComponent(id)}`;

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
