import { vi } from "vitest";

type Reply = { status: number; body?: unknown; headers?: Record<string, string> };
export type Handler = Reply | ((request: Request) => Reply | Promise<Reply>);

/** A JSON body as parsed; a multipart body as the FormData sent. */
export type RecordedRequest = { method: string; path: string; body: unknown };

/**
 * Stubs fetch with the backend's /api routes, keyed "METHOD /path", or "METHOD /path?query" to
 * match that query alone. Unlisted routes are 404.
 * A handler may return a promise, to hold a reply back while a test looks at the pending state.
 */
export function fakeBackend(routes: Record<string, Handler>): RecordedRequest[] {
  const requests: RecordedRequest[] = [];
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://frontend.test");
    // jsdom's FormData isn't one Node's Request can read, so a multipart body is kept as sent.
    const form = init?.body instanceof FormData ? init.body : null;
    const request = new Request(url, form ? { ...init, body: undefined } : init);
    const path = url.pathname;
    const text = await request.clone().text();
    const body = form ?? (text ? JSON.parse(text) : undefined);
    requests.push({ method: request.method, path, body });
    const handler =
      routes[`${request.method} ${path}${url.search}`] ?? routes[`${request.method} ${path}`];
    const reply = typeof handler === "function" ? await handler(request) : handler;
    if (!reply) return new Response(null, { status: 404 });
    const replyBody = reply.body === undefined ? null : JSON.stringify(reply.body);
    return new Response(replyBody, {
      status: reply.status,
      headers: { "content-type": "application/json", ...reply.headers },
    });
  });
  return requests;
}
