import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SignIn } from "@/components/SignIn";
import { fakeBackend } from "@/test/fake-backend";

const router = { replace: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

beforeEach(() => {
  router.replace.mockReset();
});

describe("SignIn", () => {
  it("offers Google sign-in through the backend", () => {
    render(<SignIn error={null} showDevSignIn={false} />);

    expect(screen.getByRole("link", { name: /sign in with google/i })).toHaveAttribute(
      "href",
      "/api/auth/google/sign-in",
    );
  });

  it("explains a failed Google sign-in", () => {
    render(<SignIn error="google" showDevSignIn={false} />);

    expect(screen.getByRole("alert")).toHaveTextContent(/google sign-in didn't work/i);
  });

  it("hides the development sign-in unless asked for", () => {
    render(<SignIn error={null} showDevSignIn={false} />);

    expect(screen.queryByLabelText(/email/i)).not.toBeInTheDocument();
  });

  it("signs in through the development shortcut and goes to the meetings", async () => {
    const requests = fakeBackend({ "POST /api/auth/dev-sign-in": { status: 204 } });
    render(<SignIn error={null} showDevSignIn />);

    await userEvent.type(screen.getByLabelText(/email/i), "asha@example.com");
    await userEvent.type(screen.getByLabelText(/name/i), "Asha Rao");
    await userEvent.click(screen.getByRole("button", { name: /development sign-in/i }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
    expect(requests).toContainEqual({
      method: "POST",
      path: "/api/auth/dev-sign-in",
      body: { email: "asha@example.com", name: "Asha Rao" },
    });
  });
});
