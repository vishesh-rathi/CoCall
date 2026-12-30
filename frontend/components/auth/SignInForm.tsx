"use client";

import { useSignIn } from "@clerk/nextjs";
import { ArrowLeftIcon, MailIcon, ShieldCheckIcon } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useEffectEvent, useRef, useState } from "react";

import {
  AuthHeading,
  CodeForm,
  FormError,
  GoogleButton,
  OrDivider,
  PasswordField,
  ResendButton,
  StepIcon,
  SubmitButton,
  TextField,
} from "@/components/auth/AuthFields";
import { useFinishAuth } from "@/hooks/useFinishAuth";
import { useGoogleAuth } from "@/hooks/useGoogleAuth";
import { authErrorMessage, withRedirect } from "@/lib/auth";

type Step = "credentials" | "email-code" | "authenticator";

/** Email and password, or Google; then any extra check Clerk asks for on a new device. */
export function SignInForm() {
  const { signIn, errors, fetchStatus } = useSignIn();
  const finish = useFinishAuth();
  const searchParams = useSearchParams();
  const [step, setStep] = useState<Step>("credentials");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [failure, setFailure] = useState<string | null>(null);
  const google = useGoogleAuth(signIn, setFailure);
  // The password form carries on to the next check itself; only a return from Google resumes one.
  const usedPassword = useRef(false);
  const busy = fetchStatus === "fetching";

  async function afterFactor() {
    if (signIn.status === "complete") {
      await signIn.finalize({ navigate: finish });
      return;
    }
    if (signIn.status === "needs_client_trust" || signIn.status === "needs_second_factor") {
      const usesAuthenticator = signIn.supportedSecondFactors.some((f) => f.strategy === "totp");
      if (signIn.status === "needs_second_factor" && usesAuthenticator) {
        setStep("authenticator");
        return;
      }
      const { error } = await signIn.mfa.sendEmailCode();
      if (error) return setFailure(authErrorMessage(error));
      setCode("");
      setStep("email-code");
      return;
    }
    setFailure("This account needs a step CoCall doesn't support yet. Contact your admin.");
  }

  async function handlePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFailure(null);
    usedPassword.current = true;
    const { error } = await signIn.password({ emailAddress: email.trim(), password });
    // Clerk's own errors show through `errors`, on their field or above the button.
    if (error) return;
    await afterFactor();
  }

  async function handleCode(submitted: string) {
    setFailure(null);
    const { error } =
      step === "authenticator"
        ? await signIn.mfa.verifyTOTP({ code: submitted })
        : await signIn.mfa.verifyEmailCode({ code: submitted });
    if (error) {
      setFailure(authErrorMessage(error));
      setCode("");
      return;
    }
    await afterFactor();
  }

  async function startOver() {
    await signIn.reset();
    setCode("");
    setFailure(null);
    setStep("credentials");
  }

  // Coming back from Google with a check still to do resumes at that check.
  const resuming =
    signIn.status === "needs_client_trust" || signIn.status === "needs_second_factor";
  const resume = useEffectEvent(() => void afterFactor());
  useEffect(() => {
    if (!resuming || usedPassword.current) return;
    const timer = setTimeout(resume, 0);
    return () => clearTimeout(timer);
  }, [resuming]);

  if (step !== "credentials") {
    return (
      <SecondCheck
        authenticator={step === "authenticator"}
        sentTo={signIn.identifier ?? (email || "your email")}
        code={code}
        onCodeChange={setCode}
        onSubmit={handleCode}
        failure={failure}
        busy={busy}
        onStartOver={startOver}
        onResend={async () => {
          const { error } = await signIn.mfa.sendEmailCode();
          setFailure(authErrorMessage(error));
        }}
      />
    );
  }

  return (
    <div className="space-y-8">
      <AuthHeading title="Welcome back">
        New to CoCall?{" "}
        <Link
          href={withRedirect("/sign-up", searchParams)}
          className="font-medium text-foreground underline-offset-4 hover:underline"
        >
          Create an account
        </Link>
      </AuthHeading>
      <div className="space-y-6">
        <GoogleButton busy={google.busy} onClick={google.start}>
          Continue with Google
        </GoogleButton>
        <OrDivider />
        <form onSubmit={handlePassword} className="space-y-5" noValidate={false}>
          <TextField
            label="Work email"
            type="email"
            name="email"
            autoComplete="email"
            placeholder="you@company.com"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            error={authErrorMessage(errors.fields.identifier)}
          />
          <PasswordField
            label="Password"
            name="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            error={authErrorMessage(errors.fields.password)}
            labelAside={
              <Link
                href="/forgot-password"
                className="text-[0.8125rem] font-medium text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
              >
                Forgot password?
              </Link>
            }
          />
          <FormError>{failure ?? authErrorMessage(errors.global)}</FormError>
          <SubmitButton busy={busy && !google.busy} busyLabel="Signing in…">
            Sign in
          </SubmitButton>
        </form>
      </div>
    </div>
  );
}

type SecondCheckProps = {
  /** The code comes from an authenticator app; otherwise it was emailed. */
  authenticator: boolean;
  sentTo: string;
  code: string;
  onCodeChange: (code: string) => void;
  onSubmit: (code: string) => Promise<void>;
  failure: string | null;
  busy: boolean;
  onStartOver: () => void;
  onResend: () => Promise<void>;
};

/** The extra check on a new device, or for an account with two-step verification. */
function SecondCheck({
  authenticator,
  sentTo,
  code,
  onCodeChange,
  onSubmit,
  failure,
  busy,
  onStartOver,
  onResend,
}: SecondCheckProps) {
  return (
    <div className="space-y-8">
      <StepIcon>{authenticator ? <ShieldCheckIcon /> : <MailIcon />}</StepIcon>
      <AuthHeading title={authenticator ? "Two-step verification" : "Check your email"}>
        {authenticator ? (
          "Enter the 6-digit code from your authenticator app."
        ) : (
          <>
            We sent a 6-digit code to <span className="font-medium text-foreground">{sentTo}</span>{" "}
            to confirm it&apos;s you on this device.
          </>
        )}
      </AuthHeading>
      <CodeForm
        code={code}
        onChange={onCodeChange}
        onSubmit={onSubmit}
        error={failure}
        invalid={Boolean(failure)}
        busy={busy}
        busyLabel="Verifying…"
      >
        Verify and sign in
      </CodeForm>
      <div className="flex items-center justify-between text-sm text-muted-foreground">
        <button
          type="button"
          onClick={onStartOver}
          className="inline-flex items-center gap-1.5 hover:text-foreground"
        >
          <ArrowLeftIcon className="size-3.5" /> Use a different account
        </button>
        {!authenticator && <ResendButton onResend={onResend} />}
      </div>
    </div>
  );
}
