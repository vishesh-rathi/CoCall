import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MeetingDetail } from "@/components/panel/MeetingDetail";
import { fakeBackend } from "@/test/fake-backend";
import { FIRST, ID, liveSockets, meetingPageRoutes, PATH } from "@/test/meeting-page";

liveSockets();

const launcher = () => screen.queryByRole("button", { name: /^ask cocall/i });
const panel = () => screen.queryByRole("region", { name: "Ask CoCall" });

describe("The Ask panel on the meeting page", () => {
  it("opens from the launcher with the cursor in the question box, and closes", async () => {
    fakeBackend(meetingPageRoutes());
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);

    await user.click(await screen.findByRole("button", { name: /^ask cocall/i }));

    expect(panel()).toBeVisible();
    expect(launcher()).toBeNull();
    await waitFor(() => expect(screen.getByLabelText(/your question/i)).toHaveFocus());

    await user.click(screen.getByRole("button", { name: /close the ask panel/i }));
    expect(panel()).toBeNull();
    expect(launcher()).toBeVisible();
  });

  it("opens as it was left on the next visit", async () => {
    fakeBackend(meetingPageRoutes());
    const user = userEvent.setup();
    const { unmount } = render(<MeetingDetail meetingId={ID} />);
    await user.click(await screen.findByRole("button", { name: /^ask cocall/i }));
    unmount();

    render(<MeetingDetail meetingId={ID} />);

    expect(await screen.findByRole("region", { name: "Ask CoCall" })).toBeVisible();
  });

  it("tags each answer with what it rests on", async () => {
    const turn = (id: number, extra: object) => ({
      id,
      question: `Q${id}?`,
      answer: `A${id}.`,
      from_transcript: null,
      materials: null,
      citations: null,
      web_sources: null,
      asked_at: FIRST.started_at,
      ...extra,
    });
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}/asks`]: {
          status: 200,
          body: {
            asks: [
              turn(1, {
                found: true,
                from_transcript: true,
                materials: ["pricing.pdf"],
              }),
              turn(2, { found: true, from_transcript: false, materials: [] }),
              turn(3, { found: false, from_transcript: false, materials: [] }),
            ],
          },
        },
      }),
    );
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await user.click(await screen.findByRole("button", { name: /^ask cocall/i }));

    const tags = await screen.findAllByRole("list", { name: "Sources" });
    expect(tags.map((list) => list.textContent)).toEqual([
      "In the callpricing.pdf",
      "General reply",
      "Not in the call or Materials",
    ]);
  });

  it("keeps answering while closed, and shows on the launcher that an answer is waiting", async () => {
    let finish: () => void = () => undefined;
    fakeBackend(
      meetingPageRoutes({
        [`POST ${PATH}/asks`]: () =>
          new Promise((resolve) => {
            finish = () =>
              resolve({
                status: 200,
                body: {
                  id: 1,
                  question: "Q?",
                  answer: "A.",
                  found: true,
                  from_transcript: null,
                  materials: null,
                  citations: null,
                  web_sources: null,
                  asked_at: FIRST.started_at,
                },
              });
          }),
      }),
    );
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await user.click(await screen.findByRole("button", { name: /^ask cocall/i }));
    await user.type(await screen.findByLabelText(/your question/i), "Q?{Enter}");

    await user.click(screen.getByRole("button", { name: /close the ask panel/i }));
    expect(launcher()).toHaveAccessibleName(/answering/i);
    act(() => finish());

    await waitFor(() => expect(launcher()).toHaveAccessibleName(/an answer is waiting/i));
    await user.click(launcher()!);
    expect(await screen.findByText("A.")).toBeVisible();
  });
});
