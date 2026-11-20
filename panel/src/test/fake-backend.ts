import { vi } from "vitest";

type Reply = { status: number; body?: unknown; headers?: Record<string, string> };
type Handler = Reply | ((request: Request) => Reply);

export type RecordedRequest = { method: string; path: string; body: unknown };

/** Stubs fetch with the backend's /api routes, keyed "METHOD /path". Unlisted routes are 404. */
export function fakeBackend(routes: Record<string, Handler>): RecordedRequest[] {
  const requests: RecordedRequest[] = [];
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = new Request(new URL(String(input), "http://panel.test"), init);
    const path = new URL(request.url).pathname;
    const text = await request.text();
    requests.push({ method: request.method, path, body: text ? JSON.parse(text) : undefined });
    const handler = routes[`${request.method} ${path}`];
    const reply = typeof handler === "function" ? handler(request) : handler;
    if (!reply) return new Response(null, { status: 404 });
    const body = reply.body === undefined ? null : JSON.stringify(reply.body);
    return new Response(body, {
      status: reply.status,
      headers: { "content-type": "application/json", ...reply.headers },
    });
  });
  return requests;
}
