import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { TalkTimeCard } from "@/components/panel/TalkTimeCard";
import type { Utterance } from "@/lib/api";
import { fakeBackend } from "@/test/fake-backend";
import { anUtterance, ID, MEETING, PATH } from "@/test/meeting-page";

// Keys as Recall gives them: participant ids.
const ASHA = { ...anUtterance(1, "Asha Rao", "Twelve hundred rupees.", 0), speaker_key: "100" };
const RAHUL = { ...anUtterance(2, "Rahul", "Can you do 40% off?", 5), speaker_key: "200" };
const MARK_ASHA = `PUT ${PATH}/owners-side/${ASHA.speaker_key}`;

/** The card as the page holds it: a change is the page's meeting from then on. */
function showCard({ utterances, ownersSide }: { utterances: Utterance[]; ownersSide: string[] }) {
  function Card() {
    const [side, setSide] = useState(ownersSide);
    return (
      <TalkTimeCard
        meetingId={ID}
        utterances={utterances}
        ownersSide={side}
        onChanged={(meeting) => setSide(meeting.owners_side)}
      />
    );
  }
  render(<Card />);
}

describe("TalkTimeCard", () => {
  it("marks a speaker as the Owner's side, and says what that changes", async () => {
    const requests = fakeBackend({
      [MARK_ASHA]: { status: 200, body: { ...MEETING, owners_side: [ASHA.speaker_key] } },
    });
    showCard({ utterances: [ASHA, RAHUL], ownersSide: [] });
    const asha = screen.getByRole("switch", { name: "Asha Rao speaks for our side" });
    expect(screen.getByText(/Until you do/)).toBeInTheDocument();

    await userEvent.click(asha);

    expect(requests.at(-1)?.body).toEqual({ on: true });
    await waitFor(() => expect(asha).toBeChecked());
    expect(screen.getByRole("switch", { name: "Rahul speaks for our side" })).not.toBeChecked();
    expect(screen.getByText(/only if your side said it/)).toBeInTheDocument();
  });

  it("unmarks a speaker", async () => {
    const requests = fakeBackend({
      [MARK_ASHA]: { status: 200, body: { ...MEETING, owners_side: [] } },
    });
    showCard({ utterances: [ASHA, RAHUL], ownersSide: [ASHA.speaker_key] });
    const asha = screen.getByRole("switch", { name: "Asha Rao speaks for our side" });
    expect(asha).toBeChecked();

    await userEvent.click(asha);

    expect(requests.at(-1)?.body).toEqual({ on: false });
    await waitFor(() => expect(asha).not.toBeChecked());
  });

  it("keeps one row for a speaker who renamed themselves, under their latest name", () => {
    const renamed = { ...anUtterance(3, "Asha (Acme)", "Yes.", 9), speaker_key: ASHA.speaker_key };
    showCard({ utterances: [ASHA, RAHUL, renamed], ownersSide: [] });

    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("Asha (Acme)")).toBeInTheDocument();
  });

  it("says why marking failed and leaves the speaker as they were", async () => {
    fakeBackend({ [MARK_ASHA]: { status: 404, body: { detail: "Meeting not found." } } });
    showCard({ utterances: [ASHA, RAHUL], ownersSide: [] });
    const asha = screen.getByRole("switch", { name: "Asha Rao speaks for our side" });

    await userEvent.click(asha);

    expect(await screen.findByRole("alert")).toHaveTextContent("Meeting not found.");
    expect(asha).not.toBeChecked();
  });
});
