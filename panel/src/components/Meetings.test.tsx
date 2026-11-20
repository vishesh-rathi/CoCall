import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Meetings } from "@/components/Meetings";
import { fakeBackend } from "@/test/fake-backend";

const router = { replace: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const ASHA = { email: "asha@example.com", name: "Asha Rao" };

function aMeeting(overrides: Record<string, unknown> = {}) {
  return {
    id: "6f1c0d4e-0000-4000-8000-000000000001",
    platform: "google_meet",
    url: "https://meet.google.com/abc-defg-hij",
    status: "in_call",
    created_at: "2026-11-20T10:00:00Z",
    started_at: "2026-11-20T10:01:00Z",
    ended_at: null,
    ...overrides,
  };
}

beforeEach(() => {
  router.replace.mockReset();
  router.push.mockReset();
});

describe("Meetings", () => {
  it("sends someone who isn't signed in to the sign-in page", async () => {
    fakeBackend({ "GET /api/me": { status: 401 }, "GET /api/meetings": { status: 401 } });

    render(<Meetings />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/sign-in"));
  });

  it("lists the Owner's meetings with their status", async () => {
    fakeBackend({
      "GET /api/me": { status: 200, body: ASHA },
      "GET /api/meetings": {
        status: 200,
        body: [
          aMeeting({ id: "m-2", platform: "zoom", url: "https://zoom.us/j/1", status: "joining" }),
          aMeeting({ id: "m-1", status: "ended" }),
        ],
      },
    });

    render(<Meetings />);

    const rows = await screen.findAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("https://zoom.us/j/1")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("Zoom")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("Joining")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("Google Meet")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("Ended")).toBeInTheDocument();
    expect(screen.getByText(/Asha Rao/)).toBeInTheDocument();
  });

  it("links each meeting to its settings", async () => {
    fakeBackend({
      "GET /api/me": { status: 200, body: ASHA },
      "GET /api/meetings": { status: 200, body: [aMeeting({ id: "m-1" })] },
    });

    render(<Meetings />);

    const link = await screen.findByRole("link", { name: /settings/i });
    expect(link).toHaveAttribute("href", "/meetings/m-1/settings");
  });

  it("links each meeting to its Transcript", async () => {
    fakeBackend({
      "GET /api/me": { status: 200, body: ASHA },
      "GET /api/meetings": { status: 200, body: [aMeeting({ id: "m-1" })] },
    });

    render(<Meetings />);

    const link = await screen.findByRole("link", { name: "https://meet.google.com/abc-defg-hij" });
    expect(link).toHaveAttribute("href", "/meetings/m-1");
  });

  it("says so when there are no meetings yet", async () => {
    fakeBackend({
      "GET /api/me": { status: 200, body: ASHA },
      "GET /api/meetings": { status: 200, body: [] },
    });

    render(<Meetings />);

    expect(await screen.findByText(/no meetings yet/i)).toBeInTheDocument();
  });

  it("joins a meeting from a pasted link and lists it", async () => {
    let meetings: unknown[] = [];
    const requests = fakeBackend({
      "GET /api/me": { status: 200, body: ASHA },
      "GET /api/meetings": () => ({ status: 200, body: meetings }),
      "POST /api/meetings": () => {
        meetings = [aMeeting({ status: "joining" })];
        return { status: 201, body: meetings[0] };
      },
    });
    render(<Meetings />);
    await screen.findByText(/no meetings yet/i);

    await userEvent.type(
      screen.getByLabelText(/meeting link/i),
      "https://meet.google.com/abc-defg-hij",
    );
    await userEvent.click(screen.getByRole("button", { name: /join/i }));

    expect(await screen.findByText("Joining")).toBeInTheDocument();
    expect(requests).toContainEqual({
      method: "POST",
      path: "/api/meetings",
      body: { url: "https://meet.google.com/abc-defg-hij" },
    });
    expect(screen.getByLabelText(/meeting link/i)).toHaveValue("");
  });

  it("shows why a link was refused", async () => {
    fakeBackend({
      "GET /api/me": { status: 200, body: ASHA },
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/meetings": {
        status: 422,
        body: { detail: "Not a Google Meet, Zoom or Teams link: 'https://example.com'" },
      },
    });
    render(<Meetings />);
    await screen.findByText(/no meetings yet/i);

    await userEvent.type(screen.getByLabelText(/meeting link/i), "https://example.com");
    await userEvent.click(screen.getByRole("button", { name: /join/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Not a Google Meet, Zoom or Teams link",
    );
  });

  it("lists a meeting CoCall couldn't be sent to as such, right away", async () => {
    let meetings: unknown[] = [];
    fakeBackend({
      "GET /api/me": { status: 200, body: ASHA },
      "GET /api/meetings": () => ({ status: 200, body: meetings }),
      "POST /api/meetings": () => {
        meetings = [aMeeting({ status: "failed" })];
        return { status: 502, body: { detail: "Couldn't send CoCall to the meeting" } };
      },
    });
    render(<Meetings />);
    await screen.findByText(/no meetings yet/i);

    await userEvent.type(
      screen.getByLabelText(/meeting link/i),
      "https://meet.google.com/abc-defg-hij",
    );
    await userEvent.click(screen.getByRole("button", { name: /join/i }));

    expect(await screen.findByText("Couldn't join")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't send CoCall to the meeting");
  });

  it("signs out", async () => {
    const requests = fakeBackend({
      "GET /api/me": { status: 200, body: ASHA },
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/auth/sign-out": { status: 204 },
    });
    render(<Meetings />);

    await userEvent.click(await screen.findByRole("button", { name: /sign out/i }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/sign-in"));
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain("POST /api/auth/sign-out");
  });
});
