import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MeetingSettings } from "@/components/MeetingSettings";
import { fakeBackend } from "@/test/fake-backend";

const router = { replace: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const ID = "6f1c0d4e-0000-4000-8000-000000000001";
const PATH = `/api/meetings/${ID}`;

function aMeeting(overrides: Record<string, unknown> = {}) {
  return {
    id: ID,
    platform: "google_meet",
    url: "https://meet.google.com/abc-defg-hij",
    status: "ended",
    created_at: "2026-11-20T10:00:00Z",
    started_at: "2026-11-20T10:01:00Z",
    ended_at: "2026-11-20T11:00:00Z",
    role: "owner",
    delegates: [],
    ...overrides,
  };
}

beforeEach(() => {
  router.replace.mockReset();
  router.push.mockReset();
});

describe("MeetingSettings", () => {
  it("lets the Owner add a Delegate by email", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
      [`POST ${PATH}/delegates`]: {
        status: 200,
        body: aMeeting({ delegates: ["ravi@example.com"] }),
      },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.type(await screen.findByLabelText(/delegate email/i), "Ravi@Example.com");
    await userEvent.click(screen.getByRole("button", { name: /add/i }));

    const delegates = await screen.findByRole("list", { name: /delegates/i });
    expect(within(delegates).getByText("ravi@example.com")).toBeInTheDocument();
    expect(requests).toContainEqual({
      method: "POST",
      path: `${PATH}/delegates`,
      body: { email: "Ravi@Example.com" },
    });
    expect(screen.getByLabelText(/delegate email/i)).toHaveValue("");
  });

  it("lets the Owner remove a Delegate", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting({ delegates: ["ravi@example.com"] }) },
      [`DELETE ${PATH}/delegates/ravi%40example.com`]: { status: 200, body: aMeeting() },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /remove ravi@example.com/i }));

    expect(await screen.findByText(/no delegates yet/i)).toBeInTheDocument();
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain(
      `DELETE ${PATH}/delegates/ravi%40example.com`,
    );
  });

  it("deletes the meeting only after the Owner confirms", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
      [`DELETE ${PATH}`]: { status: 204 },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /delete meeting/i }));
    expect(requests.map((r) => r.method)).not.toContain("DELETE");
    expect(screen.getByText(/can't be undone/i)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /delete permanently/i }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain(`DELETE ${PATH}`);
  });

  it("keeps the meeting when the Owner cancels deletion", async () => {
    const requests = fakeBackend({ [`GET ${PATH}`]: { status: 200, body: aMeeting() } });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /delete meeting/i }));
    await userEvent.click(screen.getByRole("button", { name: /cancel/i }));

    expect(screen.getByRole("button", { name: /delete meeting/i })).toBeInTheDocument();
    expect(requests.map((r) => r.method)).not.toContain("DELETE");
  });

  it("shows why deletion failed", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
      [`DELETE ${PATH}`]: {
        status: 502,
        body: { detail: "Couldn't make CoCall leave the call; try again" },
      },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /delete meeting/i }));
    await userEvent.click(screen.getByRole("button", { name: /delete permanently/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't make CoCall leave");
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("shows a Delegate the Delegates but no way to change them or delete", async () => {
    fakeBackend({
      [`GET ${PATH}`]: {
        status: 200,
        body: aMeeting({ role: "delegate", delegates: ["ravi@example.com"] }),
      },
    });
    render(<MeetingSettings meetingId={ID} />);

    expect(await screen.findByText("ravi@example.com")).toBeInTheDocument();
    expect(screen.getByText(/only the owner/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/delegate email/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /remove/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /delete meeting/i })).not.toBeInTheDocument();
  });

  it("says so when the meeting doesn't exist or isn't shared with you", async () => {
    fakeBackend({ [`GET ${PATH}`]: { status: 404, body: { detail: "No such meeting" } } });

    render(<MeetingSettings meetingId={ID} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("No such meeting");
  });

  it("sends someone who isn't signed in to the sign-in page", async () => {
    fakeBackend({ [`GET ${PATH}`]: { status: 401 } });

    render(<MeetingSettings meetingId={ID} />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/sign-in"));
  });
});
