import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ChatAnswersCard } from "@/components/panel/ChatAnswersCard";
import { onPage } from "@/test/meeting-feed";
import { fakeBackend } from "@/test/fake-backend";

const ID = "6f1c0d4e-0000-4000-8000-000000000001";
const STATE = `GET /api/meetings/${ID}/chat`;
const MUTE = `POST /api/meetings/${ID}/chat/mute`;

describe("ChatAnswersCard", () => {
  it("shows whether CoCall answers in chat, read from the backend", async () => {
    fakeBackend({ [STATE]: { status: 200, body: { muted: false } } });

    render(onPage(<ChatAnswersCard meetingId={ID} report={vi.fn()} />));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Answering"));
    expect(screen.getByRole("button", { name: "Mute chat answers" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("mutes and unmutes, disabled while a request is in flight", async () => {
    let reply: (value: { status: number; body: unknown }) => void = () => {};
    const requests = fakeBackend({
      [STATE]: { status: 200, body: { muted: false } },
      [MUTE]: () => new Promise((resolve) => (reply = resolve)),
    });
    render(onPage(<ChatAnswersCard meetingId={ID} report={vi.fn()} />));
    const button = await screen.findByRole("button", { name: "Mute chat answers" });
    await waitFor(() => expect(button).toBeEnabled());

    await userEvent.click(button);

    expect(button).toBeDisabled();
    expect(requests.at(-1)?.body).toEqual({ muted: true });
    reply({ status: 200, body: { muted: true } });
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Muted"));
    expect(screen.getByRole("button", { name: "Unmute chat answers" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("says why muting failed and keeps the state it had", async () => {
    fakeBackend({
      [STATE]: { status: 200, body: { muted: true } },
      [MUTE]: { status: 404, body: { detail: "Meeting not found." } },
    });
    render(onPage(<ChatAnswersCard meetingId={ID} report={vi.fn()} />));
    const button = await screen.findByRole("button", { name: "Unmute chat answers" });

    await userEvent.click(button);

    expect(await screen.findByRole("alert")).toHaveTextContent("Meeting not found.");
    expect(screen.getByRole("status")).toHaveTextContent("Muted");
  });

  it("can't be toggled before the state is known", () => {
    fakeBackend({ [STATE]: () => new Promise(() => {}) });

    render(onPage(<ChatAnswersCard meetingId={ID} report={vi.fn()} />));

    expect(screen.getByRole("status")).toHaveTextContent("Checking…");
    expect(screen.getByRole("button", { name: "Mute chat answers" })).toBeDisabled();
  });
});
