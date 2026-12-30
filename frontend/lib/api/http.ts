// The backend API, reached same-origin through the /api rewrite, so Clerk's session cookie goes
// with every request and websocket upgrade (ADR 0009).
// Every response is parsed against a schema; a mismatch is an ApiError, never a wrong-shaped value.

import { z } from "zod";

export class SignedOutError extends Error {
  constructor() {
    super("Your session has ended. Please sign in again.");
  }
}

/** What the user reads when the app itself, not the backend, can't say what went wrong. */
export const SOMETHING_WENT_WRONG =
  "Something went wrong on our side. Please try again in a minute.";
export const OFFLINE = "Couldn't reach CoCall. Check your internet connection and try again.";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/**
 * A failure as a sentence to show the user: the backend's own plain reason, or a plain one here.
 * A raw script error never reaches the screen; it goes to the console.
 */
export function messageOf(failure: unknown): string {
  if (failure instanceof ApiError || failure instanceof SignedOutError) return failure.message;
  if (typeof failure === "string") return failure;
  // `fetch` rejects with a TypeError only when the request never got an answer.
  if (failure instanceof TypeError) return OFFLINE;
  console.error(failure);
  return SOMETHING_WENT_WRONG;
}

/** The reply of a request answered with 204 No Content. */
export const NoContent = z.undefined();

export const meetingPath = (id: string) => `/api/meetings/${encodeURIComponent(id)}`;
export const permanentlyQuery = (permanently: boolean) => (permanently ? "?permanently=true" : "");

/**
 * Sends `body` as JSON, or a FormData body as it is, letting it set its own multipart content
 * type, boundary included; parses the reply against `schema`.
 */
export async function request<T>(
  schema: z.ZodType<T>,
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const response = await sendFresh(path, {
    method,
    credentials: "same-origin",
    ...encoded(body),
  });
  await throwIfFailed(response);
  const payload: unknown = response.status === 204 ? undefined : await response.json();
  const parsed = schema.safeParse(payload);
  if (!parsed.success) {
    console.error(`Unexpected response from ${method} ${path}`, parsed.error);
    throw new ApiError(response.status, SOMETHING_WENT_WRONG);
  }
  return parsed.data;
}

/** Uploads `file` as a form's one field. */
export function upload<T>(schema: z.ZodType<T>, path: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  return request(schema, "POST", path, form);
}

function encoded(body: unknown): { headers?: HeadersInit; body?: BodyInit } {
  if (body === undefined) return {};
  if (body instanceof FormData) return { body };
  return {
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  };
}

type SessionRefresher = () => Promise<unknown>;
let refreshSession: SessionRefresher | null = null;

/**
 * Clerk's session cookie lives about a minute and is renewed in the background; a tab that slept
 * can send a stale one. The signed-in shell registers Clerk's refresh here.
 */
export function setSessionRefresher(refresh: SessionRefresher | null): void {
  refreshSession = refresh;
}

/** Renews the session cookie now, if there's a session; before opening a websocket, say. */
export async function freshSession(): Promise<void> {
  await refreshSession?.();
}

/** A request that, refused as signed out, renews the session cookie and tries once more. */
export async function sendFresh(path: string, init: RequestInit): Promise<Response> {
  const response = await fetch(path, init);
  if (response.status !== 401 || !refreshSession) return response;
  await refreshSession();
  return fetch(path, init);
}

export async function throwIfFailed(response: Response): Promise<void> {
  if (response.status === 401) throw new SignedOutError();
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response));
}

const ErrorBodySchema = z.object({ detail: z.string() });

async function errorMessage(response: Response): Promise<string> {
  try {
    const parsed = ErrorBodySchema.safeParse(await response.json());
    if (parsed.success) return parsed.data.detail;
  } catch {
    // Not JSON: fall through to a generic message.
  }
  return (
    FALLBACK_BY_STATUS[response.status] ??
    (response.status >= 500 ? SOMETHING_WENT_WRONG : TRY_AGAIN)
  );
}

const TRY_AGAIN = "Something went wrong. Please try again.";
const FALLBACK_BY_STATUS: Record<number, string> = {
  403: "You don't have access to that.",
  404: "That couldn't be found. It may have been deleted.",
  413: "That file is too large to upload.",
  429: "Too many requests right now. Please wait a moment and try again.",
  502: "CoCall couldn't reach a service it depends on. Please try again in a minute.",
  503: "CoCall is busy or being updated. Please try again in a minute.",
  504: "CoCall took too long to answer. Please try again in a minute.",
};
