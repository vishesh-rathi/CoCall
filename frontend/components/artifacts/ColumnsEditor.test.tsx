import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { ColumnsEditor } from "@/components/artifacts/ColumnsEditor";
import type { ArtifactColumn } from "@/lib/api";

const PLAN: ArtifactColumn = {
  name: "Plan",
  type: "text",
  description: "The plan's name",
  options: [],
};
const TIER: ArtifactColumn = {
  name: "Tier",
  type: "enum",
  description: "Deal size",
  options: ["Small", "Large"],
};

let latest: ArtifactColumn[] = [];

function Harness({ initial = [] }: { initial?: ArtifactColumn[] }) {
  const [columns, setColumns] = useState(initial);
  return (
    <ColumnsEditor
      columns={columns}
      onChange={(next) => {
        latest = next;
        setColumns(next);
      }}
    />
  );
}

function setup(initial?: ArtifactColumn[]) {
  latest = initial ?? [];
  const user = userEvent.setup();
  render(<Harness initial={initial} />);
  return user;
}

const columnDialog = () => screen.getByRole("dialog");
const names = () =>
  within(screen.getByRole("list", { name: "Columns" }))
    .getAllByRole("button", { name: /^Edit / })
    .map((button) => button.getAttribute("aria-label")!.slice("Edit ".length));

describe("ColumnsEditor", () => {
  it("puts focus on a renamed column's row when its dialog closes", async () => {
    const user = setup([PLAN]);
    await user.click(screen.getByRole("button", { name: "Edit Plan" }));
    const name = within(columnDialog()).getByLabelText("Column name");
    await user.clear(name);
    await user.type(name, "Package");
    await user.click(within(columnDialog()).getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Edit Package" })).toHaveFocus());
  });

  it("puts focus on the first column added, whose button is gone", async () => {
    const user = setup();
    await user.click(screen.getByRole("button", { name: "Add column" }));
    await user.type(within(columnDialog()).getByLabelText("Column name"), "Plan");
    await user.type(within(columnDialog()).getByLabelText("Description"), "The plan");
    await user.click(within(columnDialog()).getByRole("button", { name: "Add column" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Edit Plan" })).toHaveFocus());
  });

  it("starts empty, inviting the first column", () => {
    setup();

    expect(screen.getByText("No columns yet")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Columns" })).not.toBeInTheDocument();
  });

  it("adds a column in its own dialog, saying under each field what's missing", async () => {
    const user = setup();
    await user.click(screen.getByRole("button", { name: "Add column" }));
    const dialog = columnDialog();
    expect(dialog).toHaveAccessibleName("Add column");
    expect(within(dialog).getByLabelText("Column name")).toHaveFocus();

    await user.click(within(dialog).getByRole("button", { name: "Add column" }));

    expect(within(dialog).getByLabelText("Column name")).toHaveAccessibleDescription(
      "Give the column a name.",
    );
    expect(within(dialog).getByLabelText("Description")).toHaveAccessibleDescription(
      expect.stringContaining("Describe what the column holds."),
    );
    expect(within(dialog).getByLabelText("Column name")).toHaveFocus();

    await user.type(within(dialog).getByLabelText("Column name"), "  Price per seat ");
    await user.click(within(dialog).getByRole("radio", { name: /Currency/ }));
    await user.type(within(dialog).getByLabelText("Description"), "Monthly price per seat");
    await user.click(within(dialog).getByRole("button", { name: "Add column" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(latest).toEqual([
      {
        name: "Price per seat",
        type: "currency",
        description: "Monthly price per seat",
        options: [],
      },
    ]);
    expect(screen.getByText("1 column")).toBeInTheDocument();
    expect(screen.getByText("Price per seat added.")).toBeInTheDocument();
  });

  it("takes an enum's options from Enter, commas and pasted lines, once each", async () => {
    const user = setup();
    await user.click(screen.getByRole("button", { name: "Add column" }));
    const dialog = columnDialog();
    await user.type(within(dialog).getByLabelText("Column name"), "Stage");
    await user.type(within(dialog).getByLabelText("Description"), "Where the deal stands");
    await user.click(within(dialog).getByRole("radio", { name: /Enum/ }));
    const options = within(dialog).getByLabelText("Options");

    await user.type(options, "Won{Enter}Lost,");
    await user.click(options);
    await user.paste("Open\nwon, On hold\n");
    expect(within(dialog).getAllByRole("button", { name: /^Remove option/ })).toHaveLength(4);
    await user.keyboard("{Backspace}");

    expect(within(dialog).getAllByRole("button", { name: /^Remove option/ })).toHaveLength(3);
    await user.type(options, "Paused");
    await user.click(within(dialog).getByRole("button", { name: "Add column" }));

    expect(latest[0]!.options).toEqual(["Won", "Lost", "Open", "Paused"]);
  });

  it("says so when pasted options don't all fit", async () => {
    const user = setup();
    await user.click(screen.getByRole("button", { name: /add column/i }));
    await user.click(screen.getByRole("radio", { name: /enum/i }));
    await user.click(screen.getByLabelText("Options"));

    await user.paste(Array.from({ length: 31 }, (_, n) => `Option ${n}`).join("\n"));

    expect(screen.getByRole("status")).toHaveTextContent(/didn't fit: up to 30 options/);
  });

  it("refuses an enum with fewer than two options", async () => {
    const user = setup();
    await user.click(screen.getByRole("button", { name: "Add column" }));
    const dialog = columnDialog();
    await user.type(within(dialog).getByLabelText("Column name"), "Stage");
    await user.type(within(dialog).getByLabelText("Description"), "Where it stands");
    await user.click(within(dialog).getByRole("radio", { name: /Enum/ }));
    await user.type(within(dialog).getByLabelText("Options"), "Won{Enter}");

    await user.click(within(dialog).getByRole("button", { name: "Add column" }));

    expect(within(dialog).getByText("Add at least two options.")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Options")).toHaveFocus();
    expect(latest).toEqual([]);
  });

  it("refuses a second column of the same name, whatever its case, and brackets", async () => {
    const user = setup([PLAN]);
    await user.click(screen.getByRole("button", { name: "Add column" }));
    const dialog = columnDialog();
    await user.type(within(dialog).getByLabelText("Column name"), "plan");
    await user.type(within(dialog).getByLabelText("Description"), "Again");
    await user.click(within(dialog).getByRole("button", { name: "Add column" }));
    expect(within(dialog).getByText("Another column already has this name.")).toBeInTheDocument();

    await user.clear(within(dialog).getByLabelText("Column name"));
    await user.type(within(dialog).getByLabelText("Column name"), "Plan [[a]");
    expect(within(dialog).getByText(/can't contain brackets/)).toBeInTheDocument();
    expect(latest).toEqual([PLAN]);
  });

  it("edits a column from its row, keeping its own name and dropping options it no longer uses", async () => {
    const user = setup([PLAN, TIER]);

    await user.click(screen.getByRole("button", { name: "Edit Tier" }));
    const dialog = columnDialog();
    expect(dialog).toHaveAccessibleName("Edit column");
    expect(within(dialog).getByLabelText("Column name")).toHaveValue("Tier");
    expect(within(dialog).getByRole("radio", { name: /Enum/ })).toBeChecked();
    await user.click(within(dialog).getByRole("radio", { name: /Text/ }));
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(latest[1]).toEqual({ ...TIER, type: "text", options: [] });
  });

  it("keeps a column as it was when its edit is cancelled", async () => {
    const user = setup([PLAN]);
    await user.click(screen.getByRole("button", { name: "Edit Plan" }));
    await user.clear(within(columnDialog()).getByLabelText("Column name"));

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(latest).toEqual([PLAN]);
  });

  it("reorders with the arrow keys on a row's handle, saying where it went", async () => {
    const user = setup([PLAN, TIER]);

    screen.getByRole("button", { name: "Reorder Tier, position 2 of 2" }).focus();
    await user.keyboard("{ArrowUp}");

    expect(names()).toEqual(["Tier", "Plan"]);
    expect(screen.getByRole("button", { name: "Reorder Tier, position 1 of 2" })).toHaveFocus();
    expect(screen.getByText("Tier moved to position 1 of 2.")).toBeInTheDocument();
    await user.keyboard("{ArrowUp}");
    expect(names()).toEqual(["Tier", "Plan"]);
  });

  it("removes a column", async () => {
    const user = setup([PLAN, TIER]);

    await user.click(screen.getByRole("button", { name: "Remove Plan" }));

    expect(names()).toEqual(["Tier"]);
    expect(screen.getByText("Plan removed.")).toBeInTheDocument();
  });

  it("keeps adding however many columns there are", () => {
    setup(Array.from({ length: 40 }, (_, n) => ({ ...PLAN, name: `Column ${n + 1}` })));

    expect(screen.getByText("40 columns")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add column" })).toBeEnabled();
  });

  it("keeps the column being written when something outside its dialog is clicked", async () => {
    const user = setup();
    await user.click(screen.getByRole("button", { name: "Add column" }));
    await user.type(within(columnDialog()).getByLabelText("Column name"), "Price");

    const overlay = document.querySelector('[data-slot="dialog-overlay"]')!;
    fireEvent.pointerDown(overlay);
    fireEvent.click(overlay);

    expect(within(columnDialog()).getByLabelText("Column name")).toHaveValue("Price");
  });

  it("leaves the dialog open for an Escape that only cancels an input method's word", async () => {
    const user = setup();
    await user.click(screen.getByRole("button", { name: "Add column" }));

    fireEvent.keyDown(columnDialog(), { key: "Escape", keyCode: 229 });

    expect(columnDialog()).toBeInTheDocument();
  });
});
