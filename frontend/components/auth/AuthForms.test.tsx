import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CodeForm } from "@/components/auth/AuthFields";
import { SignInForm } from "@/components/auth/SignInForm";
import { SignUpForm } from "@/components/auth/SignUpForm";
import { clerk } from "@/test/fake-clerk";

vi.mock("next/navigation", async () => ({
  ...(await import("@/test/fake-router")).fakeNavigationModule,
  useSearchParams: () => new URLSearchParams("redirect_url=/meetings/m-1"),
}));

beforeEach(() => {
  vi.clearAllMocks();
  clerk.signIn.status = "needs_identifier";
  clerk.signUp.status = "missing_requirements";
});

describe("SignInForm", () => {
  it("signs in with email and password and finishes the session", async () => {
    clerk.signIn.password.mockImplementation(async () => {
      clerk.signIn.status = "complete";
      return { error: null };
    });
    const user = userEvent.setup();
    render(<SignInForm />);

    await user.type(screen.getByLabelText("Work email"), "asha@example.com");
    await user.type(screen.getByLabelText("Password"), "Tide-Pool-1987");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(clerk.signIn.password).toHaveBeenCalledWith({
      emailAddress: "asha@example.com",
      password: "Tide-Pool-1987",
    });
    await waitFor(() => expect(clerk.signIn.finalize).toHaveBeenCalled());
  });

  it("asks for an emailed code when Clerk doesn't yet trust the device", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<SignInForm />);
    clerk.signIn.password.mockImplementation(async () => {
      await Promise.resolve();
      clerk.signIn.status = "needs_client_trust";
      rerender(<SignInForm />); // Clerk's hook draws the form again as the status changes.
      return { error: null };
    });

    await user.type(screen.getByLabelText("Work email"), "asha@example.com");
    await user.type(screen.getByLabelText("Password"), "Tide-Pool-1987");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Check your email")).toBeInTheDocument();
    // Time for a second code to go out, were the check resumed as well.
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(clerk.signIn.mfa.sendEmailCode).toHaveBeenCalledTimes(1);
  });

  it("offers Google, returning to where the person was headed", async () => {
    const user = userEvent.setup();
    render(<SignInForm />);

    await user.click(screen.getByRole("button", { name: /continue with google/i }));

    expect(clerk.signIn.sso).toHaveBeenCalledWith({
      strategy: "oauth_google",
      redirectUrl: "/meetings/m-1",
      redirectCallbackUrl: "/sso-callback?redirect_url=%2Fmeetings%2Fm-1",
    });
  });
});

describe("CodeForm", () => {
  it.each([
    { state: "while the code is being checked", code: "424242", busy: true, disabled: true },
    { state: "until every digit is in", code: "4242", busy: false, disabled: true },
    { state: "never, once the code is ready", code: "424242", busy: false, disabled: false },
  ])("holds its button back $state", ({ code, busy, disabled }) => {
    render(
      <CodeForm
        code={code}
        onChange={vi.fn()}
        onSubmit={vi.fn()}
        error={null}
        invalid={false}
        busy={busy}
        busyLabel="Checking…"
      >
        Verify
      </CodeForm>,
    );

    expect(screen.getByRole<HTMLButtonElement>("button").disabled).toBe(disabled);
  });
});

describe("SignUpForm", () => {
  it("refuses a password that breaks the rules without asking Clerk", async () => {
    const user = userEvent.setup();
    render(<SignUpForm />);

    await user.type(screen.getByLabelText("First name"), "Asha");
    await user.type(screen.getByLabelText("Last name"), "Rao");
    await user.type(screen.getByLabelText("Work email"), "asha@example.com");
    await user.type(screen.getByLabelText("Password"), "Short-Pass-19!");
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText(/doesn't meet every rule/)).toBeInTheDocument();
    expect(clerk.signUp.password).not.toHaveBeenCalled();
  });

  it("creates the account, then verifies the emailed code", async () => {
    clerk.signUp.verifications.verifyEmailCode.mockImplementation(async () => {
      clerk.signUp.status = "complete";
      return { error: null };
    });
    const user = userEvent.setup();
    render(<SignUpForm />);

    await user.type(screen.getByLabelText("First name"), "Asha");
    await user.type(screen.getByLabelText("Last name"), "Rao");
    await user.type(screen.getByLabelText("Work email"), "asha@example.com");
    await user.type(screen.getByLabelText("Password"), "tide pool monsoon");
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(clerk.signUp.password).toHaveBeenCalledWith({
      firstName: "Asha",
      lastName: "Rao",
      emailAddress: "asha@example.com",
      password: "tide pool monsoon",
    });
    expect(await screen.findByText("Verify your email")).toBeInTheDocument();
    expect(clerk.signUp.verifications.sendEmailCode).toHaveBeenCalled();

    await user.type(screen.getByLabelText("Digit 1 of 6"), "424242");

    await waitFor(() =>
      expect(clerk.signUp.verifications.verifyEmailCode).toHaveBeenCalledWith({ code: "424242" }),
    );
    await waitFor(() => expect(clerk.signUp.finalize).toHaveBeenCalled());
  });
});
