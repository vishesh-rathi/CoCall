import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MeetingDetail } from "@/components/panel/MeetingDetail";
import { fakeBackend } from "@/test/fake-backend";
import { ID, liveSockets, meetingPageRoutes, PATH } from "@/test/meeting-page";

liveSockets();

let downloaded: { href: string; download: string }[];

beforeEach(() => {
  downloaded = [];
  // jsdom has no object URLs.
  URL.createObjectURL = () => "blob:export";
  URL.revokeObjectURL = () => undefined;
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    downloaded.push({ href: this.href, download: this.download });
  });
});

describe("Export from the meeting page", () => {
  it("downloads the chosen transcripts in the chosen format, with a translation if asked", async () => {
    const asked: string[] = [];
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}/export`]: (request) => {
          asked.push(new URL(request.url).search);
          return {
            status: 200,
            body: "docx bytes",
            headers: {
              "content-disposition": 'attachment; filename="meeting-transcription.docx"',
            },
          };
        },
      }),
    );
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);

    await user.click(await screen.findByRole("radio", { name: "Code-mixed" }));
    await user.click(screen.getByRole("button", { name: /export/i }));
    const menu = screen.getByRole("dialog", { name: /export/i });
    // The menu starts from the script on screen.
    expect(within(menu).getByRole("radio", { name: "Code-mixed" })).toBeChecked();
    await user.click(within(menu).getByRole("radio", { name: "Both" }));
    await user.click(within(menu).getByRole("radio", { name: "Word" }));
    await user.click(within(menu).getByLabelText(/english translation/i));
    await user.click(within(menu).getByRole("button", { name: /download/i }));

    await waitFor(() =>
      expect(downloaded).toEqual([{ href: "blob:export", download: "meeting-transcription.docx" }]),
    );
    expect(asked).toEqual(["?format=docx&script=native&script=code_mixed&translation=true"]);
  });

  it("says so even once the menu is closed", async () => {
    let fail: () => void = () => undefined;
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}/export`]: () =>
          new Promise((resolve) => {
            fail = () => resolve({ status: 502, body: { detail: "The model is down." } });
          }),
      }),
    );
    const failed = vi.spyOn(toast, "error");
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await user.click(await screen.findByRole("button", { name: /export/i }));
    await user.click(screen.getByRole("button", { name: /download/i }));
    await user.keyboard("{Escape}");

    fail();

    await waitFor(() =>
      expect(failed).toHaveBeenCalledWith("Couldn't export", { description: "The model is down." }),
    );
  });

  it("says so when the Transcription could not be exported", async () => {
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}/export`]: {
          status: 502,
          body: { detail: "The export could not be produced; try again" },
        },
      }),
    );
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);

    await user.click(await screen.findByRole("button", { name: /export/i }));
    await user.click(screen.getByRole("button", { name: /download/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be produced/i);
    expect(downloaded).toEqual([]);
  });
});
