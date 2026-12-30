import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { VoiceCard } from "@/components/panel/VoiceCard";
import type { VoiceState } from "@/lib/api";
import { fakeBackend } from "@/test/fake-backend";

const ID = "6f1c0d4e-0000-4000-8000-000000000001";
const MUTE = `POST /api/meetings/${ID}/voice/mute`;

function card(state: VoiceState, onChange = vi.fn()) {
  render(<VoiceCard revision={{ current: 0 }} meetingId={ID} state={state} onChange={onChange} />);
  return { onChange };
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

  it("mutes, disabled while the request is in flight", async () => {
    let reply: (value: { status: number; body: unknown }) => void = () => {};
    const requests = fakeBackend({
      [MUTE]: () => new Promise((resolve) => (reply = resolve)),
    });
    const { onChange } = card("speaking");
    const button = screen.getByRole("button", { name: "Mute voice" });

    await userEvent.click(button);

    expect(button).toBeDisabled();
    expect(requests.at(-1)?.body).toEqual({ muted: true });
    reply({ status: 200, body: { state: "muted", muted: true } });
    await waitFor(() => expect(onChange).toHaveBeenCalledWith("muted"));
    expect(button).toBeEnabled();
  });

  it("unmutes when muted", async () => {
    const requests = fakeBackend({
      [MUTE]: { status: 200, body: { state: "idle", muted: false } },
    });
    const { onChange } = card("muted");

    await userEvent.click(screen.getByRole("button", { name: "Unmute voice" }));

    await waitFor(() => expect(onChange).toHaveBeenCalledWith("idle"));
    expect(requests.at(-1)?.body).toEqual({ muted: false });
    expect(screen.getByRole("button", { name: "Unmute voice" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("says why muting failed and leaves the state as it was", async () => {
    fakeBackend({
      [MUTE]: {
        status: 409,
        body: { detail: "This meeting was joined without voice." },
      },
    });
    const { onChange } = card("idle");

    await userEvent.click(screen.getByRole("button", { name: "Mute voice" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("joined without voice");
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Mute voice" })).toBeEnabled();
  });
});
