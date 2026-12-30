import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { PasswordField } from "@/components/auth/AuthFields";

function Controlled() {
  const [value, setValue] = useState("");
  return (
    <PasswordField label="Password" value={value} onChange={(e) => setValue(e.target.value)} />
  );
}

describe("PasswordField", () => {
  it("shows and hides what was typed, keeping it and the cursor's field", async () => {
    const user = userEvent.setup();
    render(<Controlled />);
    const field = screen.getByLabelText("Password");
    await user.type(field, "s3cret!");

    await user.click(screen.getByRole("button", { name: "Show password" }));
    expect(field).toHaveAttribute("type", "text");
    expect(field).toHaveValue("s3cret!");

    await user.click(screen.getByRole("button", { name: "Hide password" }));
    expect(field).toHaveAttribute("type", "password");
  });
});
