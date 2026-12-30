import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { ArtifactsCard, type ArtifactsSummary } from "@/components/artifacts/ArtifactsCard";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Artifact, DeckTheme } from "@/lib/api";
import { THEME_STORAGE_KEY } from "@/lib/deckThemes";
import { fakeBackend } from "@/test/fake-backend";

const ID = "6f1c0d4e-0000-4000-8000-000000000001";
const PATH = `/api/meetings/${ID}/artifacts`;

function aVersion(overrides: Partial<Artifact["versions"][number]> = {}) {
  return {
    number: 1,
    status: "ready" as const,
    title: "Follow-up for Acme",
    failure: null,
    unsupported_figures: 0,
    created_at: "2026-12-14T10:00:00Z",
    finished_at: "2026-12-14T10:01:00Z",
    change: null,
    drew_on_removed_material: false,
    ...overrides,
  };
}

function anArtifact(overrides: Partial<Artifact> = {}): Artifact {
  return {
    id: "a-1",
    kind: "document",
    request: "A follow-up recap",
    length: "standard",
    sources: ["shareable", "transcript"],
    columns: [],
    outline: null,
    theme: null,
    requested_by: "Asha Rao",
    created_at: "2026-12-14T10:00:00Z",
    versions: [aVersion()],
    revisable: true,
    purge_at: null,
    ...overrides,
  };
}

const THEMES = "/api/deck-themes";

function aLook(overrides: Partial<DeckTheme["look"]> = {}): DeckTheme["look"] {
  return {
    background: "#FFFFFF",
    ink: "#1F2937",
    strong: "#1E3A8A",
    accent: "#F59E0B",
    cover: "#1E3A8A",
    on_cover: "#FFFFFF",
    series: ["#1E3A8A", "#F59E0B", "#10B981"],
    heading_font: "Calibri",
    body_font: "Calibri",
    dark: false,
    ...overrides,
  };
}

function aTheme(overrides: Partial<DeckTheme> = {}): DeckTheme {
  return {
    key: "boardroom",
    name: "Boardroom",
    uploaded: false,
    blurb: "Navy and amber for client proposals",
    credit: "CoCall",
    look: aLook(),
    thumbnail: null,
    ...overrides,
  };
}

const PRESETS = [
  aTheme(),
  aTheme({
    key: "nord",
    name: "Nord",
    blurb: "Arctic blues, calm and clean",
    credit: "Nord by Arctic Ice Studio",
    look: aLook({ cover: "#2E3440", heading_font: "Gill Sans MT", body_font: "Gill Sans MT" }),
  }),
];

const ACME = aTheme({
  key: "0b6c3a52-0000-4000-8000-000000000009",
  name: "Acme",
  uploaded: true,
  blurb: "",
  credit: "",
  thumbnail: "data:image/jpeg;base64,AAAA",
});

/** The Artifact routes, with an empty Trash and the Presets unless `routes` says otherwise. */
function backend(routes: Parameters<typeof fakeBackend>[0]) {
  return fakeBackend({
    [`GET ${PATH}/trash`]: { status: 200, body: [] },
    [`GET ${THEMES}`]: { status: 200, body: { presets: PRESETS, uploaded: [] } },
    ...routes,
  });
}

const ignore = () => undefined;

function card(
  live: Record<string, Artifact> = {},
  sourceRevision = 1,
  onSummary?: (summary: ArtifactsSummary) => void,
) {
  return (
    <TooltipProvider>
      <ArtifactsCard
        meetingId={ID}
        live={live}
        sourceRevision={sourceRevision}
        report={ignore}
        onSummary={onSummary}
      />
    </TooltipProvider>
  );
}

type User = ReturnType<typeof userEvent.setup>;

const form = () => screen.getByRole("form", { name: "Create Artifact" });
const createButton = () => within(form()).getByRole("button", { name: /^create$/i });
const request = () => within(form()).getByLabelText("What should it be?");
const row = (name: RegExp | string) => screen.getByRole("button", { name, expanded: false });

/** Opens the New Artifact dialog from the card's header. */
async function openNew(user: User) {
  await user.click(await screen.findByRole("button", { name: "New" }));
  return screen.findByRole("dialog", { name: "New Artifact" });
}

/** Opens an Artifact's row to its Versions and Revise. */
async function openRow(user: User, name: RegExp) {
  await user.click(await screen.findByRole("button", { name, expanded: false }));
}

describe("ArtifactsCard", () => {
  it("says what it's for while there are none", async () => {
    backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
    render(card());

    expect(await screen.findByText("No Artifacts yet")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Artifacts" })).not.toBeInTheDocument();
    expect(screen.getByText(/check every flagged figure/i)).toBeInTheDocument();
  });

  it("asks, in a dialog, for the type, what it should be, the length and what to use", async () => {
    backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
    const user = userEvent.setup();
    render(card());

    const dialog = await openNew(user);

    const type = within(dialog).getByRole("radiogroup", { name: "Type" });
    expect(within(type).getByRole("radio", { name: "Document" })).toBeChecked();
    expect(within(type).getByRole("radio", { name: "Deck" })).not.toHaveAttribute(
      "aria-disabled",
      "true",
    );
    const length = within(dialog).getByRole("radiogroup", { name: "Length" });
    expect(within(length).getByRole("radio", { name: "Standard" })).toBeChecked();
    expect(within(dialog).getByText("Up to 3 pages")).toBeInTheDocument();
    expect(request()).toHaveFocus();
    expect(screen.getByRole("checkbox", { name: "Transcript so far" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Shareable Materials" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Internal Materials" })).not.toBeChecked();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("asks a Spreadsheet for its columns, each with a type and description", async () => {
    const sheet = anArtifact({
      kind: "spreadsheet",
      request: "Compare the plans",
      versions: [aVersion({ status: "queued", title: null, finished_at: null })],
      revisable: false,
    });
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}`]: { status: 201, body: sheet },
    });
    const user = userEvent.setup();
    render(card());
    const dialog = await openNew(user);

    await user.click(within(dialog).getByRole("radio", { name: "Spreadsheet" }));
    await user.click(request());
    await user.paste("Compare the plans");
    expect(within(dialog).queryByRole("radiogroup", { name: "Length" })).not.toBeInTheDocument();
    expect(within(dialog).getByText(/fills a row for every item/)).toBeInTheDocument();
    expect(createButton()).toBeDisabled();
    expect(within(dialog).getByText("Add at least one column.")).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Add column" }));
    let column = screen.getByRole("dialog", { name: "Add column" });
    await user.type(within(column).getByLabelText("Column name"), "Plan");
    await user.click(within(column).getByLabelText("Description"));
    await user.paste("The plan's name");
    // Enter saves the column, not the whole Artifact.
    await user.type(within(column).getByLabelText("Column name"), "{Enter}");
    expect(requests.some((r) => r.method === "POST")).toBe(false);

    await user.click(within(dialog).getByRole("button", { name: "Add column" }));
    column = screen.getByRole("dialog", { name: "Add column" });
    await user.type(within(column).getByLabelText("Column name"), "Tier");
    await user.click(within(column).getByRole("radio", { name: /Enum/ }));
    await user.click(within(column).getByLabelText("Description"));
    await user.paste("Deal size");
    await user.type(within(column).getByLabelText("Options"), "Small{Enter}Large,");
    await user.click(within(column).getByRole("button", { name: "Add column" }));

    screen.getByRole("button", { name: "Reorder Tier, position 2 of 2" }).focus();
    await user.keyboard("{ArrowUp}");
    await user.click(createButton());

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(requests.find((r) => r.method === "POST")?.body).toEqual({
      kind: "spreadsheet",
      request: "Compare the plans",
      sources: ["transcript", "shareable"],
      columns: [
        { name: "Tier", type: "enum", description: "Deal size", options: ["Small", "Large"] },
        { name: "Plan", type: "text", description: "The plan's name", options: [] },
      ],
    });
  });

  it("closes only the column's dialog on Escape, keeping the New Artifact one", async () => {
    backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
    const user = userEvent.setup();
    render(card());
    const dialog = await openNew(user);
    await user.click(within(dialog).getByRole("radio", { name: "Spreadsheet" }));
    await user.click(within(dialog).getByRole("button", { name: "Add column" }));

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("dialog", { name: "Add column" })).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "New Artifact" })).toBeInTheDocument();
  });

  it("asks a Deck for its length in slides, and offers an Outline", async () => {
    backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
    const user = userEvent.setup();
    render(card());
    const dialog = await openNew(user);

    await user.click(within(dialog).getByRole("radio", { name: "Deck" }));

    expect(within(dialog).getByText("Up to 12 slides")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: "Detailed" }));
    expect(within(dialog).getByText("Up to 20 slides")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Upload an Outline" })).toBeEnabled();
    await user.type(request(), "A proposal deck");
    await user.click(screen.getByRole("checkbox", { name: "Internal Materials" }));
    expect(within(dialog).getByText(/may end up in the deck/)).toBeInTheDocument();
  });

  it("reads an uploaded Outline, sends it in place of a length, and can drop it", async () => {
    const outline = { filename: "plan.md", text: "1. Today\n2. Pricing" };
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}/outlines`]: { status: 200, body: outline },
      [`POST ${PATH}`]: {
        status: 201,
        body: anArtifact({ kind: "deck", outline: "plan.md", revisable: false }),
      },
    });
    const user = userEvent.setup();
    render(card());
    const dialog = await openNew(user);
    await user.click(within(dialog).getByRole("radio", { name: "Deck" }));

    await user.upload(
      within(dialog).getByLabelText("Upload an Outline"),
      new File(["1. Today\n2. Pricing"], "plan.md", { type: "text/markdown" }),
    );

    expect(await within(dialog).findByText("plan.md")).toBeInTheDocument();
    expect(within(dialog).getByText("The Outline sets the slides, up to 20.")).toBeInTheDocument();
    expect(within(dialog).queryByRole("radiogroup", { name: "Length" })).not.toBeInTheDocument();
    const sent = requests.find((r) => r.path.endsWith("/outlines"))!.body as FormData;
    expect((sent.get("file") as File).name).toBe("plan.md");

    await user.click(within(dialog).getByRole("button", { name: "Remove the Outline plan.md" }));
    expect(within(dialog).getByRole("radiogroup", { name: "Length" })).toBeInTheDocument();
    await user.upload(
      within(dialog).getByLabelText("Upload an Outline"),
      new File(["1. Today"], "plan.md", { type: "text/markdown" }),
    );
    await within(dialog).findByText("plan.md");
    await user.type(request(), "A proposal deck");
    await user.click(createButton());

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(requests.find((r) => r.method === "POST" && r.path === PATH)!.body).toEqual({
      kind: "deck",
      request: "A proposal deck",
      sources: ["transcript", "shareable"],
      outline,
      theme: "boardroom",
    });
  });

  it("won't create a Deck while its Outline is still being read", async () => {
    let finish: () => void = () => undefined;
    backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}/outlines`]: () =>
        new Promise((resolve) => {
          finish = () => resolve({ status: 200, body: { filename: "plan.md", text: "1. Today" } });
        }),
    });
    const user = userEvent.setup();
    render(card());
    const opener = screen.getByRole("button", { name: "New" });
    await user.click(opener);
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("radio", { name: "Deck" }));
    await user.type(within(dialog).getByLabelText("What should it be?"), "A proposal");
    const create = within(dialog).getByRole("button", { name: "Create" });
    expect(create).toBeEnabled();

    await user.upload(
      within(dialog).getByLabelText("Upload an Outline"),
      new File(["1. Today"], "plan.md", { type: "text/markdown" }),
    );
    expect(create).toBeDisabled();
    finish();
    await waitFor(() => expect(create).toBeEnabled());

    // The dialog has no trigger of its own; the keyboard still comes back to New.
    await user.keyboard("{Escape}");
    await user.click(await screen.findByRole("button", { name: "Discard" }));
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it("says why a file can't be an Outline, before or after sending it", async () => {
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}/outlines`]: {
        status: 422,
        body: { detail: "“plan.md” is too long for an Outline." },
      },
    });
    const user = userEvent.setup({ applyAccept: false });
    render(card());
    const dialog = await openNew(user);
    await user.click(within(dialog).getByRole("radio", { name: "Deck" }));
    const picker = within(dialog).getByLabelText("Upload an Outline");

    await user.upload(picker, new File(["a,b"], "plan.xlsx"));
    expect(await within(dialog).findByText(/can't read “plan.xlsx” as an Outline/)).toBeVisible();
    expect(requests.some((r) => r.path.endsWith("/outlines"))).toBe(false);

    await user.upload(picker, new File(["x"], "plan.md"));
    expect(await within(dialog).findByText("“plan.md” is too long for an Outline.")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Upload an Outline" })).toBeEnabled();
  });

  describe("a Deck's Theme", () => {
    afterEach(() => window.localStorage.clear());

    const deckCreated = {
      status: 201,
      body: anArtifact({ kind: "deck", theme: { key: "nord", name: "Nord" }, revisable: false }),
    };

    it("offers the Presets as slides in their own look, Boardroom first, and sends the one chosen", async () => {
      const requests = backend({
        [`GET ${PATH}`]: { status: 200, body: [] },
        [`POST ${PATH}`]: deckCreated,
      });
      const user = userEvent.setup();
      render(card());
      const dialog = await openNew(user);
      expect(requests.some((r) => r.path === THEMES)).toBe(false); // Only fetched for a Deck.

      await user.click(within(dialog).getByRole("radio", { name: "Deck" }));

      const themes = await within(dialog).findByRole("group", { name: "Theme" });
      expect(within(themes).getByRole("radio", { name: "Boardroom" })).toBeChecked();
      expect(themes).toHaveAccessibleDescription(/Boardroom · Navy and amber/);
      await user.click(within(themes).getByRole("radio", { name: "Nord" }));
      expect(themes).toHaveAccessibleDescription(/Set in Gill Sans MT; palette from Nord/);
      await user.type(request(), "A proposal deck");
      await user.click(createButton());

      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      expect(requests.find((r) => r.method === "POST" && r.path === PATH)!.body).toMatchObject({
        kind: "deck",
        length: "standard",
        theme: "nord",
      });
      expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("nord");
    });

    it("offers to list the Themes again when they couldn't be listed", async () => {
      let reads = 0;
      backend({
        [`GET ${PATH}`]: { status: 200, body: [] },
        [`GET ${THEMES}`]: () =>
          ++reads === 1
            ? { status: 503, body: { detail: "Themes are away." } }
            : { status: 200, body: { presets: PRESETS, uploaded: [] } },
      });
      const user = userEvent.setup();
      render(card());
      const dialog = await openNew(user);
      await user.click(within(dialog).getByRole("radio", { name: "Deck" }));
      expect(await within(dialog).findByText("Themes are away.")).toBeInTheDocument();

      await user.click(within(dialog).getByRole("button", { name: "Try again" }));

      expect(await within(dialog).findByRole("radio", { name: "Nord" })).toBeInTheDocument();
      expect(within(dialog).queryByText("Themes are away.")).not.toBeInTheDocument();
    });

    it("starts the next Deck in the Theme last chosen, while it's still on offer", async () => {
      window.localStorage.setItem(THEME_STORAGE_KEY, "nord");
      backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
      const user = userEvent.setup();
      render(card());
      const dialog = await openNew(user);
      await user.click(within(dialog).getByRole("radio", { name: "Deck" }));

      expect(await within(dialog).findByRole("radio", { name: "Nord" })).toBeChecked();
    });

    it("falls back to Boardroom when the remembered Theme is gone", async () => {
      window.localStorage.setItem(THEME_STORAGE_KEY, "removed-one");
      backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
      const user = userEvent.setup();
      render(card());
      const dialog = await openNew(user);
      await user.click(within(dialog).getByRole("radio", { name: "Deck" }));

      expect(await within(dialog).findByRole("radio", { name: "Boardroom" })).toBeChecked();
    });

    it("uploads one's own Theme, chooses it at once, and sends it", async () => {
      const requests = backend({
        [`GET ${PATH}`]: { status: 200, body: [] },
        [`POST ${THEMES}`]: { status: 201, body: ACME },
        [`POST ${PATH}`]: deckCreated,
      });
      const user = userEvent.setup();
      render(card());
      const dialog = await openNew(user);
      await user.click(within(dialog).getByRole("radio", { name: "Deck" }));
      await within(dialog).findByRole("radio", { name: "Boardroom" });

      await user.upload(
        within(dialog).getByLabelText("Upload a theme"),
        new File(["pk"], "Acme.potx"),
      );

      const acme = await within(dialog).findByRole("radio", { name: "Acme" });
      expect(acme).toBeChecked();
      expect(
        within(dialog).getByText(/Your theme: its own cover and section slides/),
      ).toBeVisible();
      const sent = requests.find((r) => r.method === "POST" && r.path === THEMES)!.body as FormData;
      expect((sent.get("file") as File).name).toBe("Acme.potx");
      await user.type(request(), "A proposal deck");
      await user.click(createButton());

      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      expect(requests.find((r) => r.method === "POST" && r.path === PATH)!.body).toMatchObject({
        theme: ACME.key,
      });
    });

    it("says why a file can't be a Theme, before or after sending it", async () => {
      const requests = backend({
        [`GET ${PATH}`]: { status: 200, body: [] },
        [`POST ${THEMES}`]: {
          status: 422,
          body: { detail: "CoCall can't read “Acme.pptx” as a PowerPoint theme." },
        },
      });
      const user = userEvent.setup({ applyAccept: false });
      render(card());
      const dialog = await openNew(user);
      await user.click(within(dialog).getByRole("radio", { name: "Deck" }));
      await within(dialog).findByRole("radio", { name: "Boardroom" });
      const picker = within(dialog).getByLabelText("Upload a theme");

      await user.upload(picker, new File(["x"], "brand.key"));
      expect(await within(dialog).findByText(/can't use “brand.key” as a theme/)).toBeVisible();
      expect(requests.some((r) => r.method === "POST" && r.path === THEMES)).toBe(false);

      await user.upload(picker, new File(["x"], "Acme.pptx"));
      expect(await within(dialog).findByText(/as a PowerPoint theme/)).toBeVisible();
      expect(within(dialog).getByRole("radio", { name: "Boardroom" })).toBeChecked();
    });

    it("removes one's own Theme after asking, going back to Boardroom", async () => {
      window.localStorage.setItem(THEME_STORAGE_KEY, ACME.key);
      const requests = backend({
        [`GET ${PATH}`]: { status: 200, body: [] },
        [`GET ${THEMES}`]: { status: 200, body: { presets: PRESETS, uploaded: [ACME] } },
        [`DELETE ${THEMES}/${ACME.key}`]: { status: 204 },
      });
      const user = userEvent.setup();
      render(card());
      const dialog = await openNew(user);
      await user.click(within(dialog).getByRole("radio", { name: "Deck" }));
      expect(await within(dialog).findByRole("radio", { name: "Acme" })).toBeChecked();
      expect(
        within(dialog).queryByRole("button", { name: "Remove the theme Boardroom" }),
      ).not.toBeInTheDocument();

      await user.click(within(dialog).getByRole("button", { name: "Remove the theme Acme" }));
      const confirm = await screen.findByRole("alertdialog", { name: /Remove “Acme”/ });
      expect(within(confirm).getByText(/Decks already made in it keep it/)).toBeVisible();
      await user.click(within(confirm).getByRole("button", { name: "Remove" }));

      await waitFor(() =>
        expect(within(dialog).queryByRole("radio", { name: "Acme" })).not.toBeInTheDocument(),
      );
      expect(requests.some((r) => r.method === "DELETE")).toBe(true);
      expect(within(dialog).getByRole("radio", { name: "Boardroom" })).toBeChecked();
    });

    it("names a Deck's Theme when it's opened", async () => {
      backend({
        [`GET ${PATH}`]: {
          status: 200,
          body: [anArtifact({ kind: "deck", theme: { key: "nord", name: "Nord" } })],
        },
      });
      const user = userEvent.setup();
      render(card());

      await openRow(user, /^Follow-up for Acme/);

      expect(screen.getByText("Nord")).toBeInTheDocument();
    });
  });

  it("names a Deck's Outline when it's opened", async () => {
    backend({
      [`GET ${PATH}`]: {
        status: 200,
        body: [anArtifact({ kind: "deck", outline: "plan.md" })],
      },
    });
    const user = userEvent.setup();
    render(card());

    await openRow(user, /^Follow-up for Acme/);

    expect(screen.getByText("plan.md")).toBeInTheDocument();
  });

  it("keeps a document's length when switching to a spreadsheet and back", async () => {
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}`]: { status: 201, body: anArtifact() },
    });
    const user = userEvent.setup();
    render(card());
    const dialog = await openNew(user);
    await user.click(within(dialog).getByRole("radio", { name: "Detailed" }));
    await user.click(within(dialog).getByRole("radio", { name: "Spreadsheet" }));
    await user.click(within(dialog).getByRole("radio", { name: "Document" }));
    await user.type(request(), "A recap");

    await user.click(createButton());

    await waitFor(() =>
      expect(requests.find((r) => r.method === "POST")?.body).toMatchObject({
        kind: "document",
        length: "detailed",
      }),
    );
    expect(requests.find((r) => r.method === "POST")?.body).not.toHaveProperty("columns");
  });

  it("keeps Create off until it says what to make and something is ticked", async () => {
    backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
    const user = userEvent.setup();
    render(card());
    await openNew(user);

    expect(createButton()).toBeDisabled();
    await user.type(request(), "A recap");
    expect(createButton()).toBeEnabled();
    expect(screen.getByText("7/500")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Transcript so far" }));
    await user.click(screen.getByRole("checkbox", { name: "Shareable Materials" }));
    expect(createButton()).toBeDisabled();
    expect(screen.getByText("Tick at least one thing to use.")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Internal Materials" }));
    expect(createButton()).toBeEnabled();
    expect(screen.getByText(/may end up in the document/i)).toBeInTheDocument();
  });

  it("sends the request, closes, and lists the Artifact as Queued, then live as it's written", async () => {
    let finish: () => void = () => undefined;
    const queued = anArtifact({
      length: "short",
      versions: [aVersion({ status: "queued", title: null, finished_at: null })],
      revisable: false,
    });
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}`]: () =>
        new Promise((resolve) => {
          finish = () => resolve({ status: 201, body: queued });
        }),
    });
    const summaries: ArtifactsSummary[] = [];
    const onSummary = (summary: ArtifactsSummary) => summaries.push(summary);
    const user = userEvent.setup();
    const { rerender } = render(card({}, 1, onSummary));
    await openNew(user);

    await user.type(request(), "  A follow-up recap  ");
    await user.click(screen.getByRole("radio", { name: "Short" }));
    await user.click(createButton());

    expect(await screen.findByRole("button", { name: /creating/i })).toBeDisabled();
    finish();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const listed = await screen.findByRole("list", { name: "Artifacts" });
    expect(within(listed).getByText("Queued")).toBeInTheDocument();
    expect(within(listed).getByText("A follow-up recap")).toBeInTheDocument();
    expect(requests.find((r) => r.method === "POST")?.body).toEqual({
      kind: "document",
      request: "A follow-up recap",
      length: "short",
      sources: ["transcript", "shareable"],
    });
    expect(summaries.at(-1)).toEqual({ count: 1, writing: true });

    // One at a time: while it's written, the form says so.
    await openNew(user);
    expect(request()).toHaveValue("");
    expect(createButton()).toBeDisabled();
    expect(screen.getByText(/create opens again once it's done/i)).toBeInTheDocument();
    await user.keyboard("{Escape}");

    rerender(
      card(
        { "a-1": { ...queued, versions: [aVersion({ status: "writing", title: null })] } },
        1,
        onSummary,
      ),
    );
    await waitFor(() => expect(screen.getByText("Writing")).toBeInTheDocument());

    rerender(
      card(
        { "a-1": anArtifact({ versions: [aVersion({ unsupported_figures: 2 })] }) },
        1,
        onSummary,
      ),
    );
    await waitFor(() => expect(screen.getByText("Ready")).toBeInTheDocument());
    expect(screen.getByText("2 to check")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download v1 of Follow-up for Acme" })).toHaveAttribute(
      "href",
      `${PATH}/a-1/versions/1/file`,
    );
    expect(summaries.at(-1)).toEqual({ count: 1, writing: false });
    await openNew(user);
    await user.type(request(), "Another");
    expect(createButton()).toBeEnabled();
  });

  it("never lets an older push undo a newer status", async () => {
    backend({ [`GET ${PATH}`]: { status: 200, body: [anArtifact()] } });
    render(
      card({ "a-1": anArtifact({ versions: [aVersion({ status: "writing", title: null })] }) }),
    );

    await waitFor(() => expect(screen.getByText("Ready")).toBeInTheDocument());
    expect(screen.queryByText("Writing")).not.toBeInTheDocument();
  });

  it("shows the backend's reason when Create is refused, and keeps the dialog open", async () => {
    backend({
      [`GET ${PATH}`]: { status: 200, body: [] },
      [`POST ${PATH}`]: {
        status: 429,
        body: {
          detail:
            "You've asked for as many as CoCall writes in an hour. Please try again in 12 minutes.",
        },
      },
    });
    const user = userEvent.setup();
    render(card());
    const dialog = await openNew(user);

    await user.type(request(), "A recap");
    await user.click(createButton());

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/try again in 12 minutes/i);
    expect(request()).toHaveValue("A recap");
  });

  it("keeps each Artifact to one row until opened, however many there are", async () => {
    const many = ["One", "Two", "Three", "Four", "Five"].map((title, n) =>
      anArtifact({ id: `a-${n}`, versions: [aVersion({ title })] }),
    );
    backend({ [`GET ${PATH}`]: { status: 200, body: many } });
    const user = userEvent.setup();
    render(card());

    const listed = await screen.findByRole("list", { name: "Artifacts" });
    expect(within(listed).getAllByRole("listitem")).toHaveLength(5);
    expect(screen.queryByRole("list", { name: /versions of/i })).not.toBeInTheDocument();

    await openRow(user, /^two/i);
    expect(screen.getByRole("list", { name: "Versions of Two" })).toBeInTheDocument();
    await openRow(user, /^four/i);
    expect(screen.getByRole("list", { name: "Versions of Four" })).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Versions of Two" })).not.toBeInTheDocument();
  });

  it("lists every Version newest first, with failures, Revisions and removed Materials", async () => {
    backend({
      [`GET ${PATH}`]: {
        status: 200,
        body: [
          anArtifact({
            sources: ["internal", "transcript"],
            versions: [
              aVersion({
                number: 3,
                status: "failed",
                title: null,
                failure: "This took too long to write. Please try again.",
                change: "Make it shorter",
              }),
              aVersion({ number: 2, change: "Add the discount", drew_on_removed_material: true }),
              aVersion({ number: 1 }),
            ],
          }),
        ],
      },
    });
    const user = userEvent.setup();
    render(card());

    expect(await screen.findByText("Failed")).toBeInTheDocument();
    // The row downloads the newest Ready Version.
    expect(screen.getByRole("link", { name: "Download v2 of Follow-up for Acme" })).toBeVisible();
    await openRow(user, /^follow-up for acme/i);

    const versions = screen.getByRole("list", { name: /versions of follow-up for acme/i });
    const rows = within(versions).getAllByRole("listitem");
    expect(rows.map((r) => within(r).getByText(/^v\d$/).textContent)).toEqual(["v3", "v2", "v1"]);
    expect(within(rows[0]!).getByText(/took too long/i)).toBeInTheDocument();
    expect(within(rows[0]!).queryByRole("link")).not.toBeInTheDocument();
    expect(within(rows[1]!).getByText(/revised: “add the discount”/i)).toBeInTheDocument();
    expect(within(rows[1]!).getByText(/drew on a removed material/i)).toBeInTheDocument();
    expect(within(rows[2]!).getByRole("link", { name: /download v1/i })).toBeInTheDocument();
    expect(screen.getByText(/includes internal materials/i)).toBeInTheDocument();
    expect(screen.getByText("Asha Rao", { exact: false })).toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) =>
          element?.tagName === "P" &&
          /^Asha Rao asked at \d\d:\d\d:\d\d [AP]M for “A follow-up recap”$/.test(
            element.textContent ?? "",
          ),
      ),
    ).toBeInTheDocument();
  });

  it("revises an Artifact into a new Version from its menu", async () => {
    const revised = anArtifact({
      versions: [
        aVersion({ number: 2, status: "queued", title: null, change: "Shorter please" }),
        aVersion(),
      ],
      revisable: false,
    });
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [anArtifact()] },
      [`POST ${PATH}/a-1/revisions`]: { status: 201, body: revised },
    });
    const user = userEvent.setup();
    render(card());

    await user.click(await screen.findByRole("button", { name: "More for Follow-up for Acme" }));
    await user.click(await screen.findByRole("menuitem", { name: "Revise" }));
    const box = screen.getByRole("form", { name: /revise follow-up for acme/i });
    expect(within(box).getByLabelText("What should change?")).toHaveFocus();
    expect(within(box).getByRole("button", { name: "Revise" })).toBeDisabled();
    await user.type(within(box).getByLabelText("What should change?"), "Shorter please");
    await user.click(within(box).getByRole("button", { name: "Revise" }));

    expect(await screen.findAllByText("Queued")).not.toHaveLength(0);
    expect(screen.queryByRole("form", { name: /revise/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Revise" })).not.toBeInTheDocument();
    expect(requests.find((r) => r.method === "POST")?.body).toEqual({ change: "Shorter please" });
  });

  it("moves an Artifact to the Trash from its menu and restores it", async () => {
    const trashed = anArtifact({ purge_at: "2099-01-01T00:00:00Z" });
    let inTrash: Artifact[] = [];
    backend({
      [`GET ${PATH}`]: { status: 200, body: [anArtifact()] },
      [`GET ${PATH}/trash`]: () => ({ status: 200, body: inTrash }),
      [`DELETE ${PATH}/a-1`]: () => {
        inTrash = [trashed];
        return { status: 204 };
      },
      [`POST ${PATH}/a-1/restore`]: { status: 200, body: anArtifact() },
    });
    const user = userEvent.setup();
    render(card({ "a-1": anArtifact() }));

    await user.click(await screen.findByRole("button", { name: "More for Follow-up for Acme" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await user.click(await screen.findByRole("button", { name: /move to trash/i }));

    await waitFor(() => expect(screen.queryByRole("list", { name: "Artifacts" })).toBeNull());
    // A live copy pushed before it went to the Trash doesn't bring it back.
    expect(screen.queryByRole("link", { name: /download/i })).not.toBeInTheDocument();
    await user.click(screen.getByText("Trash"));
    await user.click(screen.getByRole("button", { name: "Restore Follow-up for Acme" }));

    expect(await screen.findByRole("list", { name: "Artifacts" })).toBeInTheDocument();
  });

  it("lists the Artifacts again after the live socket subscribes again", async () => {
    let listed: Artifact[] = [];
    backend({ [`GET ${PATH}`]: () => ({ status: 200, body: listed }) });
    const { rerender } = render(card({}, 1));
    await screen.findByText("No Artifacts yet");

    listed = [anArtifact({ requested_by: "Ravi" })];
    rerender(card({}, 2));

    expect(await screen.findByRole("list", { name: "Artifacts" })).toBeInTheDocument();
    expect(row(/^follow-up for acme/i)).toBeInTheDocument();
  });

  it("keeps a half-written Revision when a colleague revises, or its row is closed", async () => {
    const written = anArtifact();
    backend({ [`GET ${PATH}`]: { status: 200, body: [written] } });
    const user = userEvent.setup();
    const { rerender } = render(card());
    await openRow(user, /v1/);
    await user.click(screen.getByRole("button", { name: "Revise" }));
    const box = () => screen.getByLabelText("What should change?");
    await user.type(box(), "Shorter pricing");

    const theirs = {
      ...written,
      revisable: false,
      versions: [
        aVersion({ number: 2, status: "writing", finished_at: null }),
        ...written.versions,
      ],
    };
    rerender(card({ [written.id]: theirs }));
    expect(box()).toHaveValue("Shorter pricing");
    const revise = () =>
      within(screen.getByRole("form", { name: /^Revise/ })).getByRole("button", { name: "Revise" });
    expect(revise()).toBeDisabled();

    const done = {
      ...theirs,
      revisable: true,
      versions: [aVersion({ number: 2 }), ...written.versions],
    };
    rerender(card({ [written.id]: done }));
    expect(revise()).toBeEnabled();

    await user.click(screen.getByRole("button", { name: /v2/, expanded: true }));
    await openRow(user, /v2/);
    await user.click(screen.getByRole("button", { name: "Revise" }));
    expect(box()).toHaveValue("Shorter pricing");
  });

  it("leaves another Artifact's Revise box open when an earlier Revision is answered", async () => {
    const first = anArtifact();
    const second = anArtifact({
      id: "a-2",
      versions: [aVersion({ title: "Proposal for Acme" })],
    });
    const reply = Promise.withResolvers<{ status: number; body: unknown }>();
    const requests = backend({
      [`GET ${PATH}`]: { status: 200, body: [first, second] },
      [`POST ${PATH}/a-1/revisions`]: () => reply.promise,
    });
    const user = userEvent.setup();
    render(card());
    await openRow(user, /^follow-up for acme/i);
    await user.click(screen.getByRole("button", { name: "Revise" }));
    await user.type(screen.getByLabelText("What should change?"), "Shorter");
    await user.click(
      within(screen.getByRole("form", { name: /^Revise/ })).getByRole("button", { name: "Revise" }),
    );
    await openRow(user, /^proposal for acme/i);
    await user.click(screen.getByRole("button", { name: "Revise" }));

    reply.resolve({ status: 201, body: first });
    await waitFor(() => expect(requests.some((r) => r.method === "POST")).toBe(true));
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(screen.getByRole("form", { name: "Revise Proposal for Acme" })).toBeInTheDocument();
  });

  it("asks before Escape throws away what was typed for a new Artifact", async () => {
    backend({ [`GET ${PATH}`]: { status: 200, body: [] } });
    const user = userEvent.setup();
    render(card());
    await openNew(user);
    await user.type(request(), "A recap");

    await user.keyboard("{Escape}");
    await user.click(await screen.findByRole("button", { name: "Keep editing" }));
    expect(request()).toHaveValue("A recap");

    await user.keyboard("{Escape}");
    await user.click(await screen.findByRole("button", { name: "Discard" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await openNew(user);
    expect(request()).toHaveValue("");
  });
});
