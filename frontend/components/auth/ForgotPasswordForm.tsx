"use client";

import { useSignIn } from "@clerk/nextjs";
import { ArrowLeftIcon, KeyRoundIcon, MailIcon } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useState } from "react";

import {
  AuthHeading,
  CodeForm,
  FormError,
  NewPasswordField,
  ResendButton,
  StepIcon,
  SubmitButton,
  TextField,
} from "@/components/auth/AuthFields";
import { useFinishAuth } from "@/hooks/useFinishAuth";
import { authErrorMessage, meetsPasswordRules } from "@/lib/auth";

type Step = "email" | "code" | "password";

/** Email, the code Clerk sends, a new strong password; then straight in. */
export function ForgotPasswordForm() {
  const { signIn, errors, fetchStatus } = useSignIn();
  const finish = useFinishAuth();
  const [step, setStep] = useState<Step>("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [touched, setTouched] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const busy = fetchStatus === "fetching";

  async function handleEmail(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFailure(null);
    const created = await signIn.create({ identifier: email.trim() });
    if (created.error) return;
    const sent = await signIn.resetPasswordEmailCode.sendCode();
    if (sent.error) return setFailure(authErrorMessage(sent.error));
    setStep("code");
  }

  async function handleCode(submitted: string) {
    setFailure(null);
    const { error } = await signIn.resetPasswordEmailCode.verifyCode({ code: submitted });
    if (error) {
      setCode("");
      return setFailure(authErrorMessage(error));
    }
    if (signIn.status === "needs_new_password") setStep("password");
  }

  async function handlePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setTouched(true);
    setFailure(null);
    if (!meetsPasswordRules(password)) return;
    const { error } = await signIn.resetPasswordEmailCode.submitPassword({
      password,
      signOutOfOtherSessions: true,
    });
    if (error) return;
    if (signIn.status === "complete") await signIn.finalize({ navigate: finish });
    else setFailure("Your password is reset. Sign in to continue.");
  }

  const back = (
    <Link
      href="/sign-in"
      className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
    >
      <ArrowLeftIcon className="size-3.5" /> Back to sign in
    </Link>
  );

  if (step === "code") {
    return (
      <div className="space-y-8">
        <StepIcon>
          <MailIcon />
        </StepIcon>
        <AuthHeading title="Check your email">
          If <span className="font-medium text-foreground">{email}</span> has a CoCall account,
          we&apos;ve sent it a 6-digit code.
        </AuthHeading>
        <CodeForm
          code={code}
          onChange={setCode}
          onSubmit={handleCode}
          error={failure ?? authErrorMessage(errors.global)}
          invalid={Boolean(failure)}
          busy={busy}
          busyLabel="Checking…"
        >
          Continue
        </CodeForm>
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          {back}
          <ResendButton
            onResend={async () => {
              const { error } = await signIn.resetPasswordEmailCode.sendCode();
              setFailure(authErrorMessage(error));
            }}
          />
        </div>
      </div>
    );
  }

  if (step === "password") {
    return (
      <div className="space-y-8">
        <StepIcon>
          <KeyRoundIcon />
        </StepIcon>
        <AuthHeading title="Choose a new password">
          You&apos;ll be signed out everywhere else, for safety.
        </AuthHeading>
        <form onSubmit={handlePassword} className="space-y-5">
          <NewPasswordField
            label="New password"
            autoFocus
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            touched={touched}
            error={authErrorMessage(errors.fields.password)}
          />
          <FormError>{failure ?? authErrorMessage(errors.global)}</FormError>
          <SubmitButton busy={busy} busyLabel="Saving…">
            Reset password and sign in
          </SubmitButton>
        </form>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <StepIcon>
        <KeyRoundIcon />
      </StepIcon>
      <AuthHeading title="Reset your password">
        Enter the email you use for CoCall and we&apos;ll send you a code.
      </AuthHeading>
      <form onSubmit={handleEmail} className="space-y-5">
        <TextField
          label="Work email"
          type="email"
          autoComplete="email"
          placeholder="you@company.com"
          autoFocus
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          error={authErrorMessage(errors.fields.identifier)}
        />
        <FormError>{failure ?? authErrorMessage(errors.global)}</FormError>
        <SubmitButton busy={busy} busyLabel="Sending…">
          Send reset code
        </SubmitButton>
      </form>
      {back}
    </div>
  );
}
