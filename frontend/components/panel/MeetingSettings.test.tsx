import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MeetingSettings } from "@/components/panel/MeetingSettings";
import { fakeBackend } from "@/test/fake-backend";
import { router } from "@/test/fake-router";
import { ID, MEETING, PATH } from "@/test/meeting-page";

const aMeeting = (overrides: Record<string, unknown> = {}) => ({
  ...MEETING,
  status: "ended",
  ended_at: "2026-11-20T11:00:00Z",
  ...overrides,
});

describe("MeetingSettings", () => {
  it("reads the meeting again after a passing failure", async () => {
    let reads = 0;
    fakeBackend({
      [`GET ${PATH}`]: () =>
        ++reads === 1
          ? { status: 503, body: { detail: "Restarting." } }
          : { status: 200, body: aMeeting() },
    });
    render(<MeetingSettings meetingId={ID} />);

    expect(await screen.findByText("Restarting.")).toBeInTheDocument();
    expect(
      await screen.findByLabelText(/delegate email/i, {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Restarting.")).not.toBeInTheDocument();
  });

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

  it("keeps the email typed when the Delegate couldn't be added", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
      [`POST ${PATH}/delegates`]: { status: 422, body: { detail: "That isn't an email." } },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.type(await screen.findByLabelText(/delegate email/i), "ravi@example");
    await userEvent.click(screen.getByRole("button", { name: /add/i }));

    expect(await screen.findByText("That isn't an email.")).toBeInTheDocument();
    expect(screen.getByLabelText(/delegate email/i)).toHaveValue("ravi@example");
  });

  it("lets the Owner remove a Delegate", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: {
        status: 200,
        body: aMeeting({ delegates: ["ravi@example.com"] }),
      },
      [`DELETE ${PATH}/delegates/ravi%40example.com`]: {
        status: 200,
        body: aMeeting(),
      },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /remove ravi@example.com/i }));

    expect(await screen.findByText(/no delegates yet/i)).toBeInTheDocument();
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain(
      `DELETE ${PATH}/delegates/ravi%40example.com`,
    );
  });

  it("moves the meeting to the Trash only after the Owner confirms", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
      [`DELETE ${PATH}`]: { status: 204 },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /delete meeting/i }));
    expect(requests.map((r) => r.method)).not.toContain("DELETE");
    expect(screen.getByText(/purged for good after 7 days/i)).toHaveTextContent(
      /copies already sent to sarvam, openrouter, recall and tinyfish are outside that/i,
    );

    await userEvent.click(screen.getByRole("button", { name: /move to trash/i }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain(`DELETE ${PATH}`);
  });

  it("deletes the meeting permanently from the same dialog, after asking once more", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
      [`DELETE ${PATH}?permanently=true`]: { status: 204 },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /delete meeting/i }));
    await userEvent.click(screen.getByRole("button", { name: /^delete permanently…$/i }));
    expect(screen.getByText(/can't be restored or undone/i)).toHaveTextContent(
      /if cocall is still in the call, it leaves first/i,
    );
    expect(requests.map((r) => r.method)).not.toContain("DELETE");

    await userEvent.click(screen.getByRole("button", { name: /^delete permanently$/i }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
    expect(requests.filter((r) => r.method === "DELETE")).toHaveLength(1);
  });

  it("starts over at Move to Trash when the dialog is opened again", async () => {
    fakeBackend({ [`GET ${PATH}`]: { status: 200, body: aMeeting() } });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /delete meeting/i }));
    await userEvent.click(screen.getByRole("button", { name: /^delete permanently…$/i }));
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: /delete meeting/i }));

    expect(screen.getByRole("button", { name: /move to trash/i })).toBeInTheDocument();
  });

  it("keeps the meeting when the Owner cancels deletion", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /delete meeting/i }));
    await userEvent.click(screen.getByRole("button", { name: /cancel/i }));

    expect(screen.getByRole("button", { name: /delete meeting/i })).toBeInTheDocument();
    expect(requests.map((r) => r.method)).not.toContain("DELETE");
  });

  it("keeps the dialog open to say why deletion failed", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
      [`DELETE ${PATH}`]: {
        status: 502,
        body: { detail: "Couldn't make CoCall leave the call; try again" },
      },
    });
    render(<MeetingSettings meetingId={ID} />);

    await userEvent.click(await screen.findByRole("button", { name: /delete meeting/i }));
    await userEvent.click(screen.getByRole("button", { name: /move to trash/i }));

    const dialog = screen.getByRole("alertdialog");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Couldn't make CoCall leave",
    );
    expect(within(dialog).getByRole("button", { name: /move to trash/i })).toBeEnabled();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("lets the Owner turn Web checks off", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting() },
      [`PATCH ${PATH}`]: { status: 200, body: aMeeting({ web_checks: false }) },
    });
    render(<MeetingSettings meetingId={ID} />);

    const webChecks = await screen.findByRole("switch", {
      name: /check claims and look things up on the web/i,
    });
    expect(webChecks).toBeChecked();
    await userEvent.click(webChecks);

    await waitFor(() => expect(webChecks).not.toBeChecked());
    expect(requests).toContainEqual({
      method: "PATCH",
      path: PATH,
      body: { web_checks: false },
    });
  });

  it("lets the Owner name the client company, saving only a change", async () => {
    const requests = fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: aMeeting({ client_name: "Acme" }) },
      [`PATCH ${PATH}`]: { status: 200, body: aMeeting({ client_name: "Acme Logistics" }) },
    });
    render(<MeetingSettings meetingId={ID} />);

    const client = await screen.findByLabelText(/client company/i);
    const save = screen.getByRole("button", { name: /^save$/i });
    expect(client).toHaveValue("Acme");
    expect(save).toBeDisabled();
    await userEvent.clear(client);
    await userEvent.type(client, "Acme Logistics ");
    await userEvent.click(save);

    await waitFor(() => expect(save).toBeDisabled());
    expect(requests).toContainEqual({
      method: "PATCH",
      path: PATH,
      body: { client_name: "Acme Logistics" },
    });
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
    expect(
      screen.getByRole("switch", {
        name: /check claims and look things up on the web/i,
      }),
    ).toBeDisabled();
    expect(screen.getByLabelText(/client company/i)).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^save$/i })).not.toBeInTheDocument();
  });

  it("says so when the meeting doesn't exist or isn't shared with you", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 404, body: { detail: "No such meeting" } },
    });

    render(<MeetingSettings meetingId={ID} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("No such meeting");
  });

  it("sends someone who isn't signed in to the sign-in page", async () => {
    fakeBackend({ [`GET ${PATH}`]: { status: 401 } });

    render(<MeetingSettings meetingId={ID} />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/sign-in"));
  });
});
