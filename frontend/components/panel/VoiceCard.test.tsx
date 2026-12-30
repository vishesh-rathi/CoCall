import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { VoiceCard } from "@/components/panel/VoiceCard";
import type { VoiceState } from "@/lib/api";
import { aFeed, onPage } from "@/test/meeting-feed";

function card(voice: VoiceState | null, muteVoice = vi.fn(async () => undefined)) {
  render(onPage(<VoiceCard />, { ...aFeed({ voice }), muteVoice }));
  return muteVoice;
}

describe("VoiceCard", () => {
  it.each([
    ["idle", "Ready", /say “Hey CoCall” and ask/],
    ["listening", "Listening", /Waiting for their question/],
    ["thinking", "Thinking", /Internal Materials are never used aloud/],
    ["speaking", "Speaking", /talks over CoCall pauses or stops it/],
    ["muted", "Muted", /Voice paused by the host’s team/],
  ] as const)("shows the %s state", (state, label, detail) => {
    card(state);

    const status = screen.getByRole("status");
    expect(status).toHaveTextContent(label);
    expect(status).toHaveTextContent(detail);
  });

  it("shows nothing until told what the voice is doing", () => {
    card(null);

    expect(screen.queryByRole("region", { name: "Voice" })).toBeNull();
  });

  it("mutes, disabled while the request is in flight", async () => {
    let done = () => {};
    const muteVoice = card(
      "speaking",
      vi.fn(() => new Promise<undefined>((resolve) => (done = () => resolve(undefined)))),
    );
    const button = screen.getByRole("button", { name: "Mute voice" });

    await userEvent.click(button);

    expect(button).toBeDisabled();
    expect(muteVoice).toHaveBeenCalledWith(true);
    done();
    await waitFor(() => expect(button).toBeEnabled());
  });

  it("unmutes when muted", async () => {
    const muteVoice = card("muted");
    const button = screen.getByRole("button", { name: "Unmute voice" });
    expect(button).toHaveAttribute("aria-pressed", "true");

    await userEvent.click(button);

    expect(muteVoice).toHaveBeenCalledWith(false);
  });

  it("says why muting failed and leaves the state as it was", async () => {
    card(
      "idle",
      vi.fn(() => Promise.reject(new Error("This meeting was joined without voice."))),
    );

    await userEvent.click(screen.getByRole("button", { name: "Mute voice" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mute voice" })).toBeEnabled();
  });
});
