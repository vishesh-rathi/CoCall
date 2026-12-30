import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { describe, expect, it, vi } from "vitest";

import { Meetings } from "@/components/meetings/Meetings";
import { ThemeProvider } from "@/components/shell/ThemeProvider";
import { fakeBackend } from "@/test/fake-backend";
import { clerk } from "@/test/fake-clerk";
import { router } from "@/test/fake-router";
import { MEETING } from "@/test/meeting-page";

const EMPTY_TRASH = { "GET /api/meetings/trash": { status: 200, body: [] } };

const aMeeting = (overrides: Record<string, unknown> = {}) => ({
  ...MEETING,
  ...overrides,
});

describe("Meetings", () => {
  it("sends someone who isn't signed in to the sign-in page", async () => {
    fakeBackend({
      ...EMPTY_TRASH,
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 401 },
    });

    render(<Meetings />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/sign-in"));
  });

  it("lists the Owner's meetings with their status", async () => {
    fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": {
        status: 200,
        body: [
          aMeeting({
            id: "m-2",
            platform: "zoom",
            url: "https://zoom.us/j/1",
            status: "joining",
          }),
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
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [aMeeting({ id: "m-1" })] },
    });

    render(<Meetings />);

    const link = await screen.findByRole("link", { name: /settings/i });
    expect(link).toHaveAttribute("href", "/meetings/m-1/settings");
  });

  it("links each meeting to its Transcript", async () => {
    fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [aMeeting({ id: "m-1" })] },
    });

    render(<Meetings />);

    const [row] = await screen.findAllByRole("listitem");
    expect(within(row!).getByRole("link", { name: /2026/ })).toHaveAttribute(
      "href",
      "/meetings/m-1",
    );
  });

  it("says so when there are no meetings yet", async () => {
    fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
    });

    render(<Meetings />);

    expect(await screen.findByText(/no meetings yet/i)).toBeInTheDocument();
  });

  it("joins a meeting from a pasted link and opens its page", async () => {
    const requests = fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/meetings": {
        status: 201,
        body: aMeeting({ id: "m-new", status: "joining" }),
      },
    });
    render(<Meetings />);
    await screen.findByText(/no meetings yet/i);

    await userEvent.type(
      screen.getByLabelText(/meeting link/i),
      "https://meet.google.com/abc-defg-hij",
    );
    await userEvent.click(screen.getByRole("button", { name: /join/i }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/meetings/m-new"));
    expect(screen.getByRole("button", { name: /opening meeting/i })).toBeDisabled();
    expect(requests).toContainEqual({
      method: "POST",
      path: "/api/meetings",
      body: { url: "https://meet.google.com/abc-defg-hij", voice: true, client_name: "" },
    });
    expect(screen.getByLabelText(/meeting link/i)).toHaveValue("");
  });

  it("says a colleague's CoCall is already in the call when it opens their meeting", async () => {
    const info = vi.spyOn(toast, "info");
    fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/meetings": { status: 201, body: aMeeting({ id: "theirs", role: "delegate" }) },
    });
    render(<Meetings />);
    await userEvent.type(screen.getByLabelText("Meeting link"), "https://zoom.us/j/1");
    await userEvent.click(screen.getByRole("button", { name: /join with cocall/i }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/meetings/theirs"));
    expect(info).toHaveBeenCalledWith(expect.stringMatching(/already in this call/));
  });

  it("joins without voice when the Owner turns it off", async () => {
    const requests = fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/meetings": {
        status: 201,
        body: aMeeting({ status: "joining", voice: false }),
      },
    });
    render(<Meetings />);
    await screen.findByText(/no meetings yet/i);
    const voice = screen.getByRole("switch", { name: /speak in the call/i });
    expect(voice).toBeChecked();

    await userEvent.click(voice);
    await userEvent.type(
      screen.getByLabelText(/meeting link/i),
      "https://meet.google.com/abc-defg-hij",
    );
    await userEvent.click(screen.getByRole("button", { name: /join/i }));

    await waitFor(() =>
      expect(requests).toContainEqual({
        method: "POST",
        path: "/api/meetings",
        body: { url: "https://meet.google.com/abc-defg-hij", voice: false, client_name: "" },
      }),
    );
  });

  it("sends the client company named, so web searches leave it out", async () => {
    const requests = fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/meetings": {
        status: 201,
        body: aMeeting({ status: "joining", client_name: "Acme Logistics" }),
      },
    });
    render(<Meetings />);
    await screen.findByText(/no meetings yet/i);

    await userEvent.type(screen.getByLabelText(/client company/i), "  Acme Logistics ");
    await userEvent.type(
      screen.getByLabelText(/meeting link/i),
      "https://meet.google.com/abc-defg-hij",
    );
    await userEvent.click(screen.getByRole("button", { name: /join/i }));

    await waitFor(() =>
      expect(requests).toContainEqual({
        method: "POST",
        path: "/api/meetings",
        body: {
          url: "https://meet.google.com/abc-defg-hij",
          voice: true,
          client_name: "Acme Logistics",
        },
      }),
    );
    expect(screen.getByLabelText(/client company/i)).toHaveValue("");
  });

  it("shows why a link was refused", async () => {
    fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/meetings": {
        status: 422,
        body: {
          detail: "Not a Google Meet, Zoom or Teams link: 'https://example.com'",
        },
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
      ...EMPTY_TRASH,
      "GET /api/meetings": () => ({ status: 200, body: meetings }),
      "POST /api/meetings": () => {
        meetings = [aMeeting({ status: "failed" })];
        return {
          status: 502,
          body: { detail: "Couldn't send CoCall to the meeting" },
        };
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

  it("changes the theme from the keyboard, keeping the menu open", async () => {
    fakeBackend({ ...EMPTY_TRASH, "GET /api/meetings": { status: 200, body: [] } });
    const user = userEvent.setup();
    render(
      <ThemeProvider>
        <Meetings />
      </ThemeProvider>,
    );

    await user.click(screen.getByRole("button", { name: "Account" }));
    const dark = screen.getByRole("menuitemradio", { name: "Dark" });
    while (document.activeElement !== dark) {
      const before = document.activeElement;
      await user.keyboard("{ArrowDown}");
      expect(document.activeElement).not.toBe(before);
    }
    await user.keyboard("{Enter}");

    await waitFor(() => expect(dark).toHaveAttribute("aria-checked", "true"));
    expect(document.documentElement).toHaveClass("dark");
  });

  it("keeps saying why a meeting wasn't restored when the list is read again", async () => {
    let reads = 0;
    fakeBackend({
      "GET /api/meetings/trash": {
        status: 200,
        body: [aMeeting({ id: "m-1", purge_at: "2026-12-29T10:00:00Z" })],
      },
      "GET /api/meetings": () => {
        reads += 1;
        return { status: 200, body: [] };
      },
      "POST /api/meetings/trash/m-1/restore": {
        status: 409,
        body: { detail: "Couldn't restore it." },
      },
    });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<Meetings />);

    await user.click(await screen.findByRole("button", { name: /^restore/i, hidden: true }));
    await screen.findByText("Couldn't restore it.");
    const before = reads;
    await vi.advanceTimersByTimeAsync(5100);

    expect(reads).toBeGreaterThan(before);
    expect(screen.getByText("Couldn't restore it.")).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("signs out through Clerk", async () => {
    fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
    });
    render(<Meetings />);

    await userEvent.click(await screen.findByRole("button", { name: /account/i }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /sign out/i }));

    await waitFor(() => expect(clerk.signOut).toHaveBeenCalledWith({ redirectUrl: "/sign-in" }));
  });

  it("restores a meeting from the Owner's Trash", async () => {
    let meetings: unknown[] = [];
    const requests = fakeBackend({
      "GET /api/meetings": () => ({ status: 200, body: meetings }),
      "GET /api/meetings/trash": {
        status: 200,
        body: [
          aMeeting({
            id: "m-1",
            status: "ended",
            purge_at: "2099-01-01T00:00:00Z",
          }),
        ],
      },
      "POST /api/meetings/trash/m-1/restore": () => {
        meetings = [aMeeting({ id: "m-1", status: "ended" })];
        return { status: 200, body: meetings[0] };
      },
    });
    const user = userEvent.setup();
    render(<Meetings />);

    await user.click(await screen.findByText("Trash"));
    await user.click(screen.getByRole("button", { name: /restore google meet/i }));

    expect(await screen.findByRole("link", { name: /google meet meeting/i })).toBeInTheDocument();
    expect(screen.queryByText("Trash")).toBeNull();
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain(
      "POST /api/meetings/trash/m-1/restore",
    );
  });

  it("deletes a meeting in the Trash permanently only after a stronger confirmation", async () => {
    const requests = fakeBackend({
      "GET /api/meetings": { status: 200, body: [] },
      "GET /api/meetings/trash": {
        status: 200,
        body: [
          aMeeting({
            id: "m-1",
            status: "ended",
            purge_at: "2099-01-01T00:00:00Z",
          }),
        ],
      },
      "DELETE /api/meetings/m-1?permanently=true": { status: 204 },
    });
    const user = userEvent.setup();
    render(<Meetings />);

    await user.click(await screen.findByText("Trash"));
    await user.click(
      screen.getByRole("button", {
        name: /delete google meet .* permanently/i,
      }),
    );
    expect(requests.map((r) => r.method)).not.toContain("DELETE");
    await user.click(screen.getByRole("button", { name: /^delete permanently$/i }));

    await waitFor(() => expect(screen.queryByText("Trash")).toBeNull());
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain("DELETE /api/meetings/m-1");
  });

  it("stays where the reader went when a join finishes after they left", async () => {
    let finish = () => {};
    fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/meetings": () =>
        new Promise((resolve) => (finish = () => resolve({ status: 201, body: aMeeting() }))),
    });
    const { unmount } = render(<Meetings />);
    await userEvent.type(screen.getByLabelText("Meeting link"), "https://zoom.us/j/1");
    await userEvent.click(screen.getByRole("button", { name: /join with cocall/i }));
    unmount();

    await act(async () => finish());
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));

    expect(router.push).not.toHaveBeenCalled();
  });

  it("joins from a link without https://, and takes just the link from a pasted invite", async () => {
    const requests = fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": { status: 200, body: [] },
      "POST /api/meetings": { status: 422, body: { detail: "No." } },
    });
    render(<Meetings />);
    const link = screen.getByLabelText("Meeting link");
    const joined = () => requests.filter((r) => r.method === "POST").map((r) => r.body);

    await userEvent.type(link, "meet.google.com/abc-defg-hij");
    await userEvent.click(screen.getByRole("button", { name: /join with cocall/i }));
    await screen.findByText("No.");
    expect(joined()).toEqual([
      expect.objectContaining({ url: "https://meet.google.com/abc-defg-hij" }),
    ]);

    await userEvent.clear(link);
    await userEvent.click(link);
    await userEvent.paste("Join the call:\nhttps://us02web.zoom.us/j/123?pwd=a.b\nPasscode: 42");
    expect(link).toHaveValue("https://us02web.zoom.us/j/123?pwd=a.b");
  });

  it("says why a meeting failed", async () => {
    const reason = "Nobody let CoCall in within 10 minutes.";
    fakeBackend({
      ...EMPTY_TRASH,
      "GET /api/meetings": {
        status: 200,
        body: [aMeeting({ status: "failed", failure_reason: reason })],
      },
    });
    render(<Meetings />);

    expect(await screen.findByText(reason)).toBeInTheDocument();
  });
});
