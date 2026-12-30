import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MeetingMaterials } from "@/components/materials/MeetingMaterials";
import { INDEXING_POLL_MS } from "@/hooks/useMaterials";
import { SignedOutError } from "@/lib/api";
import type { ReportRead } from "@/lib/reading";
import { aFeed, onPage } from "@/test/meeting-feed";
import { fakeBackend } from "@/test/fake-backend";

const ID = "6f1c0d4e-0000-4000-8000-000000000001";
const PATH = `/api/meetings/${ID}/materials`;
const DAY_MS = 24 * 60 * 60 * 1000;
const LATER = "2099-01-01T00:00:00Z";

function aMaterial(overrides: Record<string, unknown> = {}) {
  return {
    id: "m-1",
    filename: "pricing.pdf",
    sharing: "internal",
    state: "ready",
    failure: null,
    retryable: false,
    uploaded_by: "asha@example.com",
    uploaded_at: "2026-11-20T09:00:00Z",
    purge_at: null,
    screened: true,
    left_out: [],
    ...overrides,
  };
}

/** The Materials routes, with an empty Trash unless `routes` says otherwise. */
function backend(routes: Parameters<typeof fakeBackend>[0]) {
  return fakeBackend({ [`GET ${PATH}/trash`]: { status: 200, body: [] }, ...routes });
}

afterEach(() => {
  vi.useRealTimers();
});

function showMaterials(report: ReportRead = () => undefined, onProblem = vi.fn(), feed = aFeed()) {
  render(onPage(<MeetingMaterials meetingId={ID} report={report} onProblem={onProblem} />, feed));
}

function materialsList() {
  return screen.getByRole("list", { name: "Materials" });
}

describe("MeetingMaterials", () => {
  it("lists each Material with its state and sharing, Internal by default", async () => {
    backend({
      [`GET ${PATH}`]: {
        status: 200,
        body: [aMaterial(), aMaterial({ id: "m-2", filename: "deck.pptx", sharing: "shareable" })],
      },
    });
    showMaterials();

    const pricing = (await screen.findByText("pricing.pdf")).closest("li")!;
    expect(within(pricing).getByText("Ready")).toBeInTheDocument();
    expect(within(pricing).getByRole("link", { name: "pricing.pdf" })).toHaveAttribute(
      "href",
      `${PATH}/m-1/file`,
    );
    const sharing = within(pricing).getByRole("radiogroup", { name: /sharing of pricing\.pdf/i });
    expect(within(sharing).getByRole("radio", { name: "Internal" })).toBeChecked();
    const deck = screen.getByRole("radiogroup", { name: /sharing of deck\.pptx/i });
    expect(within(deck).getByRole("radio", { name: "Shareable" })).toBeChecked();
    expect(screen.getByText(/internal materials are never used in answers/i)).toBeInTheDocument();
  });

  it("shows a Material as Checking until it is screened, then names the pages and passages left out", async () => {
    backend({
      [`GET ${PATH}`]: {
        status: 200,
        body: [
          aMaterial({ screened: false }),
          aMaterial({ id: "m-2", filename: "deck.pdf", left_out: ["page 2", "page 5"] }),
          aMaterial({ id: "m-3", filename: "notes.txt", left_out: [""] }),
          aMaterial({ id: "m-4", filename: "prices.pdf", left_out: ["a passage on page 3"] }),
        ],
      },
    });
    showMaterials();

    const pricing = (await screen.findByText("pricing.pdf")).closest("li")!;
    expect(within(pricing).getByText("Checking")).toBeInTheDocument();
    const deck = screen.getByText("deck.pdf").closest("li")!;
    expect(within(deck).getByText(/left out of answers: page 2, page 5/i)).toBeInTheDocument();
    const notes = screen.getByText("notes.txt").closest("li")!;
    expect(within(notes).getByText(/left out of answers: it reads like/i)).toBeInTheDocument();
    const prices = screen.getByText("prices.pdf").closest("li")!;
    expect(
      within(prices).getByText(/left out of answers: a passage on page 3, which reads like/i),
    ).toBeInTheDocument();
  });

  it("says so when there are no Materials yet", async () => {
    backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
    showMaterials();

    expect(await screen.findByText(/no materials yet/i)).toBeInTheDocument();
  });

  it("uploads a file, showing that it's uploading, and lists it as Internal", async () => {
    let finish: () => void = () => undefined;
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}`]: () =>
        new Promise((resolve) => {
          finish = () => resolve({ status: 201, body: aMaterial({ filename: "notes.md" }) });
        }),
    });
    const user = userEvent.setup();
    showMaterials();
    await screen.findByText(/no materials yet/i);

    const file = new File(["# Notes"], "notes.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/upload a material/i), file);

    expect(await screen.findByRole("button", { name: /uploading/i })).toBeDisabled();
    finish();
    const sharing = await screen.findByRole("radiogroup", { name: /sharing of notes\.md/i });
    expect(within(sharing).getByRole("radio", { name: "Internal" })).toBeChecked();
    expect(screen.getByRole("button", { name: /^upload$/i })).toBeEnabled();
    const sent = requests.find((r) => r.method === "POST")!.body as FormData;
    expect((sent.get("file") as File).name).toBe("notes.md");
  });

  it("shows why an upload was refused", async () => {
    backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}`]: { status: 422, body: { detail: "This PDF is password-protected" } },
    });
    const user = userEvent.setup();
    showMaterials();
    await screen.findByText(/no materials yet/i);

    await user.upload(
      screen.getByLabelText(/upload a material/i),
      new File(["x"], "huge.pdf", { type: "application/pdf" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(/password-protected/i);
    expect(screen.getByText(/no materials yet/i)).toBeInTheDocument();
  });

  it("refuses a file it can't read, or an empty one, without sending it", async () => {
    const requests = backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
    // A file picker's "All files" option lets any file through the accept list.
    const user = userEvent.setup({ applyAccept: false });
    showMaterials();
    await screen.findByText(/no materials yet/i);
    const picker = screen.getByLabelText(/upload a material/i);

    await user.upload(picker, new File(["x"], "logo.png", { type: "image/png" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "CoCall can't read \u201clogo.png\u201d. Upload a PDF, Word, PowerPoint, Excel, CSV, text or Markdown file.",
    );

    await user.upload(picker, new File([], "notes.txt", { type: "text/plain" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/\u201cnotes\.txt\u201d is empty/);
    expect(requests.filter((r) => r.method === "POST")).toEqual([]);
  });

  it("marks a Material Shareable", async () => {
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [aMaterial()] },
      [`PATCH ${PATH}/m-1`]: { status: 200, body: aMaterial({ sharing: "shareable" }) },
    });
    const user = userEvent.setup();
    showMaterials();

    await user.click(await screen.findByRole("radio", { name: "Shareable" }));

    await waitFor(() => expect(screen.getByRole("radio", { name: "Shareable" })).toBeChecked());
    expect(requests).toContainEqual({
      method: "PATCH",
      path: `${PATH}/m-1`,
      body: { sharing: "shareable" },
    });
  });

  it("moves a Material to the Trash only after confirmation", async () => {
    let trash: unknown[] = [];
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [aMaterial()] },
      [`GET ${PATH}/trash`]: () => ({ status: 200, body: trash }),
      [`DELETE ${PATH}/m-1`]: () => {
        trash = [aMaterial({ purge_at: new Date(Date.now() + 7.5 * DAY_MS).toISOString() })];
        return { status: 204 };
      },
    });
    const user = userEvent.setup();
    showMaterials();

    await user.click(await screen.findByRole("button", { name: /delete pricing\.pdf/i }));
    expect(screen.getByText(/purged for good after 7 days/i)).toBeInTheDocument();
    expect(screen.getByText(/sarvam, openrouter, recall and tinyfish/i)).toBeInTheDocument();
    expect(requests.map((r) => r.method)).not.toContain("DELETE");

    await user.click(screen.getByRole("button", { name: /move to trash/i }));

    expect(await screen.findByText(/no materials yet/i)).toBeInTheDocument();
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain(`DELETE ${PATH}/m-1`);
    await user.click(await screen.findByText("Trash"));
    const trashed = within(screen.getByRole("list", { name: "Trash" }));
    expect(trashed.getByText("pricing.pdf")).toBeVisible();
    expect(trashed.getByText("7 days left")).toBeVisible();
  });

  it("restores a Material from the Trash, Indexing again", async () => {
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`GET ${PATH}/trash`]: { status: 200, body: [aMaterial({ purge_at: LATER })] },
      [`POST ${PATH}/m-1/restore`]: { status: 200, body: aMaterial({ state: "indexing" }) },
    });
    const user = userEvent.setup();
    showMaterials();

    await user.click(await screen.findByText("Trash"));
    await user.click(screen.getByRole("button", { name: /restore pricing\.pdf/i }));

    const restored = within(materialsList()).getByText("pricing.pdf").closest("li")!;
    expect(within(restored).getByText("Indexing")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Trash" })).toBeNull();
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain(`POST ${PATH}/m-1/restore`);
  });

  it("deletes a Material permanently from the first dialog, after asking once more", async () => {
    const requests = backend({
      [`GET ${PATH}`]: () => ({ status: 200, body: purged ? [] : [aMaterial()] }),
      [`DELETE ${PATH}/m-1?permanently=true`]: () => {
        purged = true;
        return { status: 204 };
      },
    });
    let purged = false;
    const user = userEvent.setup();
    showMaterials();

    await user.click(await screen.findByRole("button", { name: /delete pricing\.pdf/i }));
    await user.click(screen.getByRole("button", { name: /^delete permanently…$/i }));
    expect(screen.getByText(/can't be restored or undone/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^back$/i }));
    expect(screen.getByRole("button", { name: /move to trash/i })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^delete permanently…$/i }));
    expect(requests.map((r) => r.method)).not.toContain("DELETE");

    await user.click(screen.getByRole("button", { name: /^delete permanently$/i }));

    expect(await screen.findByText(/no materials yet/i)).toBeInTheDocument();
    expect(requests.filter((r) => r.method === "DELETE")).toHaveLength(1);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("deletes a Material in the Trash permanently only after a stronger confirmation", async () => {
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`GET ${PATH}/trash`]: { status: 200, body: [aMaterial({ purge_at: LATER })] },
      [`DELETE ${PATH}/m-1?permanently=true`]: { status: 204 },
    });
    const user = userEvent.setup();
    showMaterials();

    await user.click(await screen.findByText("Trash"));
    await user.click(screen.getByRole("button", { name: /delete pricing\.pdf permanently/i }));
    expect(screen.getByText(/can't be restored or undone/i)).toBeInTheDocument();
    expect(requests.map((r) => r.method)).not.toContain("DELETE");

    await user.click(screen.getByRole("button", { name: /^delete permanently$/i }));

    await waitFor(() => expect(screen.queryByText("Trash")).toBeNull());
    expect(requests.map((r) => `${r.method} ${r.path}`)).toContain(`DELETE ${PATH}/m-1`);
  });

  it("shows why a Material failed", async () => {
    backend({
      [`GET ${PATH}`]: {
        status: 200,
        body: [aMaterial({ state: "failed", failure: "The file couldn't be read" })],
      },
    });
    showMaterials();

    const pricing = (await screen.findByText("pricing.pdf")).closest("li")!;
    expect(within(pricing).getByText("Failed")).toBeInTheDocument();
    expect(within(pricing).getByText("The file couldn't be read")).toBeInTheDocument();
  });

  it("offers Try again for a failed sharing update, sending the same sharing again", async () => {
    const failed = aMaterial({
      sharing: "shareable",
      state: "failed",
      failure: "CoCall couldn't update this file just now.",
      retryable: true,
    });
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [failed] },
      [`PATCH ${PATH}/m-1`]: {
        status: 200,
        body: { ...failed, state: "indexing", failure: null, retryable: false },
      },
    });
    const user = userEvent.setup();
    showMaterials();

    const pricing = (await screen.findByText("pricing.pdf")).closest("li")!;
    await user.click(within(pricing).getByRole("button", { name: /try again/i }));

    await waitFor(() =>
      expect(requests.find((r) => r.method === "PATCH")?.body).toEqual({ sharing: "shareable" }),
    );
  });

  it("offers no Try again for a file that has to be uploaded again", async () => {
    backend({
      [`GET ${PATH}`]: {
        status: 200,
        body: [aMaterial({ state: "failed", failure: "Delete it and upload it again." })],
      },
    });
    showMaterials();

    const pricing = (await screen.findByText("pricing.pdf")).closest("li")!;
    expect(within(pricing).queryByRole("button", { name: /try again/i })).toBeNull();
  });

  it("re-reads the Materials while any is Indexing, and stops once none is", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let state = "indexing";
    const requests = backend({
      [`GET ${PATH}`]: () => ({ status: 200, body: [aMaterial({ state })] }),
    });
    showMaterials();
    expect(await screen.findByText("Indexing")).toBeInTheDocument();

    state = "ready";
    await act(() => vi.advanceTimersByTimeAsync(INDEXING_POLL_MS));
    expect(await screen.findByText("Ready")).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(INDEXING_POLL_MS * 3));
    expect(requests.filter((r) => r.method === "GET" && r.path === PATH)).toHaveLength(2);
  });

  it("waits to be told of changes while the feed is connected, and asks once it isn't", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let state = "indexing";
    const requests = backend({
      [`GET ${PATH}`]: () => ({ status: 200, body: [aMaterial({ state })] }),
    });
    const reads = () => requests.filter((r) => r.method === "GET" && r.path === PATH).length;
    const feed = aFeed({ connected: true });
    showMaterials(undefined, undefined, feed);
    await screen.findByText("Indexing");

    await act(() => vi.advanceTimersByTimeAsync(INDEXING_POLL_MS * 3));
    expect(reads()).toBe(1);
    feed.outdate("materials");
    await waitFor(() => expect(reads()).toBe(2));

    feed.set({ connected: false });
    state = "ready";
    await act(() => vi.advanceTimersByTimeAsync(INDEXING_POLL_MS));
    expect(await screen.findByText("Ready")).toBeInTheDocument();
  });

  it("never brings back a deleted Material with a re-read that started before the delete", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let reads = 0;
    let releaseStale: () => void = () => undefined;
    const indexing = [
      aMaterial({ state: "indexing" }),
      aMaterial({ id: "m-2", filename: "b.pdf" }),
    ];
    backend({
      [`GET ${PATH}`]: () => {
        reads += 1;
        if (reads === 1) return { status: 200, body: indexing };
        // Any read after the delete no longer holds the Material.
        if (reads > 2) return { status: 200, body: indexing.slice(1) };
        // The poll's read: answered only after the delete, with the list from before it.
        return new Promise((resolve) => {
          releaseStale = () => resolve({ status: 200, body: indexing });
        });
      },
      [`DELETE ${PATH}/m-1`]: { status: 204 },
    });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    showMaterials();
    await screen.findByText("Indexing");
    await act(() => vi.advanceTimersByTimeAsync(INDEXING_POLL_MS));

    await user.click(screen.getByRole("button", { name: /delete pricing\.pdf/i }));
    await user.click(screen.getByRole("button", { name: /move to trash/i }));
    await waitFor(() => expect(within(materialsList()).queryByText("pricing.pdf")).toBeNull());
    await act(async () => releaseStale());

    expect(within(materialsList()).queryByText("pricing.pdf")).toBeNull();
    expect(within(materialsList()).getByText("b.pdf")).toBeInTheDocument();
  });

  it("keeps the Material when deletion is cancelled", async () => {
    const requests = backend({ [`GET ${PATH}`]: { status: 200, body: [aMaterial()] } });
    const user = userEvent.setup();
    showMaterials();

    await user.click(await screen.findByRole("button", { name: /delete pricing\.pdf/i }));
    await user.click(screen.getByRole("button", { name: /cancel/i }));

    expect(within(materialsList()).getByText("pricing.pdf")).toBeInTheDocument();
    expect(requests.map((r) => r.method)).not.toContain("DELETE");
  });

  it("hands a signed-out failure to the page", async () => {
    backend({ [`GET ${PATH}`]: { status: 401 } });
    const report = vi.fn();
    showMaterials(report);

    await waitFor(() =>
      expect(report).toHaveBeenCalledWith(
        "materials",
        expect.any(SignedOutError),
        expect.any(Function),
      ),
    );
  });

  it("tells the page when an upload or a Material failed", async () => {
    let listing = [aMaterial()];
    backend({
      [`GET ${PATH}`]: () => ({ status: 200, body: listing }),
      [`POST ${PATH}`]: { status: 413 },
    });
    const onProblem = vi.fn();
    showMaterials(undefined, onProblem);
    await screen.findByText("pricing.pdf");
    expect(onProblem).toHaveBeenLastCalledWith(false);

    await userEvent.upload(
      screen.getByLabelText("Upload a Material"),
      new File(["x"], "big.pdf", { type: "application/pdf" }),
    );
    await waitFor(() => expect(onProblem).toHaveBeenLastCalledWith(true));
    cleanup();

    listing = [aMaterial({ state: "failed", failure: "Couldn't read it." })];
    const another = vi.fn();
    showMaterials(undefined, another);
    await waitFor(() => expect(another).toHaveBeenLastCalledWith(true));
  });
});

it("does not show Internal after a newer Panel made a file Shareable again", async () => {
  let finish = () => {};
  let listing = aMaterial({ sharing: "shareable" });
  backend({
    [`GET ${PATH}`]: () => ({ status: 200, body: [listing] }),
    [`PATCH ${PATH}/m-1`]: () =>
      new Promise((resolve) => {
        finish = () => resolve({ status: 200, body: aMaterial() });
      }),
  });
  const report = vi.fn();
  const feed = aFeed();
  showMaterials(report, undefined, feed);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("radio", { name: "Internal" }));
  listing = aMaterial({ sharing: "shareable", filename: "current.pdf" });
  feed.outdate("materials");
  await screen.findByText("current.pdf");
  await act(async () => finish());
  expect(screen.getByRole("radio", { name: "Shareable" })).toBeChecked();
});
