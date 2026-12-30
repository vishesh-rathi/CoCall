import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  deleteMeeting,
  downloadExport,
  type ExportRequest,
  freshSession,
  joinMeeting,
  listAsks,
  listMeetings,
  liveTranscriptUrl,
  materialFileLabel,
  materialFileUrl,
  messageOf,
  OFFLINE,
  SOMETHING_WENT_WRONG,
  parseLiveMessage,
  removeDelegate,
  setSessionRefresher,
  SignedOutError,
  uploadMaterial,
} from "@/lib/api";

const meeting = {
  id: "m 1",
  platform: "google_meet",
  url: "https://meet.google.com/abc-defg-hij",
  status: "in_call",
  created_at: "2026-11-20T10:00:00Z",
  started_at: null,
  ended_at: null,
  role: "owner",
  delegates: [],
  web_checks: true,
  voice: true,
  client_name: null,
  owners_side: [],
  purge_at: null,
  hearing: true,
  failure_reason: null,
};

it("reads a meeting from a backend that doesn't say whether it hears or why it failed", async () => {
  const { hearing, failure_reason, ...older } = meeting;
  replies(json(200, [older]));

  await expect(listMeetings()).resolves.toEqual([{ ...older, hearing, failure_reason }]);
});

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });

/** Stubs fetch with replies given in turn; returns the mock to look at the requests. */
function replies(...responses: Response[]) {
  const fetch = vi.fn<(path: string, init: RequestInit) => Promise<Response>>();
  for (const response of responses) fetch.mockResolvedValueOnce(response);
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => setSessionRefresher(null));

describe("requests", () => {
  it("sends JSON with the session cookie and parses the reply", async () => {
    const fetch = replies(json(201, meeting));
    await expect(joinMeeting("https://meet.google.com/abc-defg-hij", true)).resolves.toEqual(
      meeting,
    );
    expect(fetch).toHaveBeenCalledWith("/api/meetings", {
      method: "POST",
      credentials: "same-origin",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        url: "https://meet.google.com/abc-defg-hij",
        voice: true,
        client_name: "",
      }),
    });
  });

  it("sends no body or content type when there's nothing to send", async () => {
    const fetch = replies(json(200, [meeting]));
    await listMeetings();
    expect(fetch).toHaveBeenCalledWith("/api/meetings", {
      method: "GET",
      credentials: "same-origin",
      headers: undefined,
      body: undefined,
    });
  });

  it("lets a file set its own multipart content type", async () => {
    const material = {
      id: "x",
      filename: "deck.pdf",
      sharing: "internal",
      state: "indexing",
      failure: null,
      retryable: false,
      uploaded_by: "a@example.com",
      uploaded_at: "2026-11-20T10:00:00Z",
      purge_at: null,
      screened: false,
      left_out: [],
    };
    const fetch = replies(json(201, material));
    const file = new File(["text"], "deck.pdf");
    await expect(uploadMaterial("m1", file)).resolves.toEqual(material);
    const init = fetch.mock.calls[0]![1];
    expect(init.headers).toBeUndefined();
    expect((init.body as FormData).get("file")).toBeInstanceOf(File);
  });

  it("encodes ids and emails in paths", async () => {
    const fetch = replies(json(200, meeting));
    await removeDelegate("m 1", "a+b@example.com");
    expect(fetch.mock.calls[0]![0]).toBe("/api/meetings/m%201/delegates/a%2Bb%40example.com");
  });

  it("reads no body from 204 No Content", async () => {
    replies(new Response(null, { status: 204 }));
    await expect(deleteMeeting("m1")).resolves.toBeUndefined();
  });

  it("deletes permanently only when asked to", async () => {
    const fetch = replies(new Response(null, { status: 204 }), new Response(null, { status: 204 }));
    await deleteMeeting("m1");
    await deleteMeeting("m1", true);
    expect(fetch.mock.calls.map(([path]) => path)).toEqual([
      "/api/meetings/m1",
      "/api/meetings/m1?permanently=true",
    ]);
  });

  it("reads every status and platform the backend sends", async () => {
    const statuses = ["created", "joining", "in_call", "ended", "failed"];
    const platforms = ["google_meet", "zoom", "teams"];
    const meetings = [
      ...statuses.map((status) => ({ ...meeting, status })),
      ...platforms.map((platform) => ({ ...meeting, platform })),
    ];
    replies(json(200, meetings));
    await expect(listMeetings()).resolves.toEqual(meetings);
  });

  it("unwraps the Ask conversation", async () => {
    replies(json(200, { asks: [] }));
    await expect(listAsks("m1")).resolves.toEqual([]);
  });
});

describe("failures", () => {
  it("turns a reply of the wrong shape into an ApiError, never a wrong-shaped value", async () => {
    replies(json(200, [{ ...meeting, status: "dancing" }]));
    const failure = await listMeetings().catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({
      status: 200,
      message: SOMETHING_WENT_WRONG,
    });
  });

  it("refuses a body where none was expected", async () => {
    replies(json(200, { deleted: true }));
    await expect(deleteMeeting("m1")).rejects.toBeInstanceOf(ApiError);
  });

  it("gives the backend's own reason for a refusal", async () => {
    replies(json(409, { detail: "Already in that meeting" }));
    await expect(listMeetings()).rejects.toMatchObject({
      status: 409,
      message: "Already in that meeting",
    });
  });

  it("says something generic when the reason isn't readable", async () => {
    replies(new Response("<html>Bad gateway</html>", { status: 502 }));
    await expect(listMeetings()).rejects.toMatchObject({
      status: 502,
      message: "CoCall couldn't reach a service it depends on. Please try again in a minute.",
    });
    replies(json(500, { error: "boom" }));
    await expect(listMeetings()).rejects.toMatchObject({
      message: SOMETHING_WENT_WRONG,
    });
    replies(json(418, { detail: [{ loc: ["body"], msg: "teapot" }] }));
    await expect(listMeetings()).rejects.toMatchObject({
      message: "Something went wrong. Please try again.",
    });
  });
});

describe("a stale session", () => {
  it("is renewed once and the request tried again", async () => {
    const refresh = vi.fn(async () => undefined);
    setSessionRefresher(refresh);
    const fetch = replies(json(401, { detail: "Not signed in" }), json(200, [meeting]));
    await expect(listMeetings()).resolves.toEqual([meeting]);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(fetch.mock.calls[1]).toEqual(fetch.mock.calls[0]);
  });

  it("means signed out when the retry is refused too, without trying a third time", async () => {
    const refresh = vi.fn(async () => undefined);
    setSessionRefresher(refresh);
    const fetch = replies(json(401, {}), json(401, {}), json(200, [meeting]));
    await expect(listMeetings()).rejects.toBeInstanceOf(SignedOutError);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("means signed out straight away when there's no session to renew", async () => {
    const fetch = replies(json(401, {}), json(200, [meeting]));
    await expect(listMeetings()).rejects.toBeInstanceOf(SignedOutError);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("isn't renewed for other failures", async () => {
    const refresh = vi.fn(async () => undefined);
    setSessionRefresher(refresh);
    replies(json(403, { detail: "Only the Owner can do that" }));
    await expect(listMeetings()).rejects.toMatchObject({ status: 403 });
    expect(refresh).not.toHaveBeenCalled();
  });

  it("can be renewed ahead of time, and doing so without a session does nothing", async () => {
    await expect(freshSession()).resolves.toBeUndefined();
    const refresh = vi.fn(async () => undefined);
    setSessionRefresher(refresh);
    await freshSession();
    expect(refresh).toHaveBeenCalledTimes(1);
  });
});

describe("downloadExport", () => {
  const request: ExportRequest = {
    format: "pdf",
    scripts: ["native", "code_mixed"],
    translation: true,
  };

  it("asks for each transcript wanted, and names the file", async () => {
    const fetch = replies(
      new Response("%PDF", {
        status: 200,
        headers: {
          "content-disposition": 'attachment; filename="Standup 20 Nov.pdf"',
        },
      }),
    );
    const exported = await downloadExport("m 1", request);
    expect(exported.filename).toBe("Standup 20 Nov.pdf");
    expect(fetch.mock.calls[0]![1]).toEqual({ credentials: "same-origin" });
    expect(await exported.blob.text()).toBe("%PDF");
    const url = new URL(fetch.mock.calls[0]![0], "http://frontend.test");
    expect(url.pathname).toBe("/api/meetings/m%201/export");
    expect(url.searchParams.get("format")).toBe("pdf");
    expect(url.searchParams.getAll("script")).toEqual(["native", "code_mixed"]);
    expect(url.searchParams.get("translation")).toBe("true");
    expect([...url.searchParams.keys()]).toEqual(["format", "script", "script", "translation"]);
  });

  it("refuses an export that came without a file name", async () => {
    replies(new Response("%PDF", { status: 200 }));
    await expect(downloadExport("m1", request)).rejects.toMatchObject({
      status: 200,
      message: SOMETHING_WENT_WRONG,
    });
    replies(
      new Response("%PDF", {
        status: 200,
        headers: { "content-disposition": "attachment" },
      }),
    );
    await expect(downloadExport("m1", request)).rejects.toBeInstanceOf(ApiError);
    replies(
      new Response("%PDF", {
        status: 200,
        headers: { "content-disposition": 'filename=""' },
      }),
    );
    await expect(downloadExport("m1", request)).rejects.toBeInstanceOf(ApiError);
  });

  it("fails like any request", async () => {
    replies(json(404, { detail: "No such meeting" }));
    await expect(downloadExport("m1", request)).rejects.toMatchObject({
      status: 404,
      message: "No such meeting",
    });
  });

  it("renews a stale session once, like any request", async () => {
    setSessionRefresher(async () => undefined);
    replies(
      json(401, {}),
      new Response("x", {
        status: 200,
        headers: { "content-disposition": 'filename="a.md"' },
      }),
    );
    await expect(downloadExport("m1", request)).resolves.toMatchObject({
      filename: "a.md",
    });
  });
});

describe("parseLiveMessage", () => {
  const utterance = {
    id: 1,
    speaker: "Asha",
    speaker_key: "100",
    started_at: "2026-11-20T10:00:00Z",
    ended_at: "2026-11-20T10:00:02Z",
    text: "नमस्ते",
    code_mixed_text: "namaste",
    language: "hi-IN",
    by_agent: false,
  };

  it("reads an Utterance sent before the Agent spoke as a participant's", () => {
    const older: Record<string, unknown> = { ...utterance };
    delete older.by_agent;
    expect(parseLiveMessage(JSON.stringify({ type: "utterance", utterance: older }))).toEqual({
      type: "utterance",
      utterance,
    });
  });

  it("reads each kind of message", () => {
    expect(parseLiveMessage('{"type":"subscribed"}')).toEqual({
      type: "subscribed",
    });
    expect(parseLiveMessage(JSON.stringify({ type: "utterance", utterance }))).toEqual({
      type: "utterance",
      utterance,
    });
    const verdict = {
      id: 2,
      utterance_id: 1,
      claim: "c",
      outcome: "conflicting",
      correction: null,
      findings: [
        {
          source: "materials",
          outcome: "supported",
          citation: {
            kind: "material",
            material_id: null,
            filename: "deck.pdf",
            location: "page 3",
            passage: "p",
            quote: "q",
          },
          correction: null,
        },
        {
          source: "web",
          outcome: "contradicted",
          citation: {
            kind: "web",
            url: "https://rbi.org.in/x",
            domain: "rbi.org.in",
            title: "t",
            quote: "q",
            published: null,
            trust_reason: "The regulator",
          },
          correction: "c",
        },
      ],
    };
    expect(parseLiveMessage(JSON.stringify({ type: "verdict", verdict }))).toEqual({
      type: "verdict",
      verdict,
    });
  });

  it("ignores what it doesn't understand", () => {
    for (const data of [
      "",
      "not json",
      "null",
      "[]",
      '{"type":"unknown"}',
      '{"utterance":{}}',
      JSON.stringify({
        type: "utterance",
        utterance: { ...utterance, id: "1" },
      }),
      JSON.stringify({
        type: "utterance",
        utterance: { ...utterance, id: 1.5 },
      }),
      JSON.stringify({
        type: "verdict",
        verdict: { id: 1, outcome: "unverifiable" },
      }),
    ]) {
      expect(parseLiveMessage(data), data).toBeNull();
    }
  });

  it("ignores anything that isn't text", () => {
    for (const data of [
      null,
      undefined,
      42,
      { type: "subscribed" },
      ['{"type":"subscribed"}'],
      new ArrayBuffer(2),
    ]) {
      expect(parseLiveMessage(data)).toBeNull();
    }
  });
});

describe("messageOf", () => {
  it("gives the backend's plain reason, and never a raw script error", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    expect(messageOf(new ApiError(500, "Broken"))).toBe("Broken");
    expect(messageOf(new SignedOutError())).toBe("Your session has ended. Please sign in again.");
    expect(messageOf("plain")).toBe("plain");
    expect(messageOf(new TypeError("Failed to fetch"))).toBe(OFFLINE);
    expect(messageOf(new RangeError("Invalid time value"))).toBe(SOMETHING_WENT_WRONG);
    expect(messageOf(404)).toBe(SOMETHING_WENT_WRONG);
  });
});

describe("materialFileUrl", () => {
  it("opens the original at a cited PDF page, and otherwise at the start", () => {
    const file = "/api/meetings/m%201/materials/x/file";
    expect(materialFileUrl("m 1", "x", "page 412")).toBe(`${file}#page=412`);
    expect(materialFileUrl("m 1", "x", "slide 3")).toBe(file);
    expect(materialFileUrl("m 1", "x", "sheet Q3")).toBe(file);
    expect(materialFileUrl("m 1", "x")).toBe(file);
  });

  it("says where the link opens: at a PDF page, or the file for a slide, sheet or whole file", () => {
    expect(materialFileLabel("page 412")).toBe("Open page 412");
    expect(materialFileLabel("slide 3")).toBe("Open the file");
    expect(materialFileLabel("sheet Q3")).toBe("Open the file");
    expect(materialFileLabel()).toBe("Open the file");
  });
});

describe("liveTranscriptUrl", () => {
  it("reaches the websocket on this origin", () => {
    expect(liveTranscriptUrl("m 1")).toBe(
      `ws://${window.location.host}/api/meetings/m%201/transcript/live`,
    );
  });

  it("uses a secure websocket on a page served over https", () => {
    vi.stubGlobal("window", {
      location: { protocol: "https:", host: "cocall.example" },
    });
    expect(liveTranscriptUrl("m 1")).toBe(
      "wss://cocall.example/api/meetings/m%201/transcript/live",
    );
  });
});
