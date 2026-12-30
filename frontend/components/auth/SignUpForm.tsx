"use client";

import { useSignUp } from "@clerk/nextjs";
import { ArrowLeftIcon, MailCheckIcon } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { type FormEvent, useState } from "react";

import {
  AuthHeading,
  CodeForm,
  FormError,
  GoogleButton,
  OrDivider,
  NewPasswordField,
  ResendButton,
  StepIcon,
  SubmitButton,
  TextField,
} from "@/components/auth/AuthFields";
import { useFinishAuth } from "@/hooks/useFinishAuth";
import { useGoogleAuth } from "@/hooks/useGoogleAuth";
import { authErrorMessage, meetsPasswordRules, withRedirect } from "@/lib/auth";

/** First and last name, email and a long password, then the code Clerk emails; or Google, already verified. */
export function SignUpForm() {
  const { signUp, errors, fetchStatus } = useSignUp();
  const searchParams = useSearchParams();
  const [step, setStep] = useState<"details" | "verify">("details");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [touched, setTouched] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const google = useGoogleAuth(signUp, setFailure);
  const busy = fetchStatus === "fetching";

  // Clerk requires both names, so ask for them apart rather than guess where one ends.
  const firstNameError = touched && !firstName.trim() ? "Enter your first name." : null;
  const lastNameError = touched && !lastName.trim() ? "Enter your last name." : null;

  async function handleDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setTouched(true);
    setFailure(null);
    if (!firstName.trim() || !lastName.trim() || !meetsPasswordRules(password)) return;
    const { error } = await signUp.password({
      firstName: firstName.trim(),
      lastName: lastName.trim(),
      emailAddress: email.trim(),
      password,
    });
    if (error) return;
    const sent = await signUp.verifications.sendEmailCode();
    if (sent.error) return setFailure(authErrorMessage(sent.error));
    setStep("verify");
  }

  if (step === "verify") {
    return <VerifyEmail typedEmail={email} onChangeEmail={() => setStep("details")} />;
  }

  return (
    <div className="space-y-8">
      <AuthHeading title="Create your account">
        Already have one?{" "}
        <Link
          href={withRedirect("/sign-in", searchParams)}
          className="font-medium text-foreground underline-offset-4 hover:underline"
        >
          Sign in
        </Link>
      </AuthHeading>
      <div className="space-y-6">
        <GoogleButton busy={google.busy} onClick={google.start}>
          Sign up with Google
        </GoogleButton>
        <OrDivider />
        <form onSubmit={handleDetails} className="space-y-5">
          <div className="grid gap-5 sm:grid-cols-2 sm:gap-3">
            <TextField
              label="First name"
              name="given-name"
              autoComplete="given-name"
              placeholder="Asha"
              required
              value={firstName}
              onChange={(event) => setFirstName(event.target.value)}
              error={firstNameError ?? authErrorMessage(errors.fields.firstName)}
            />
            <TextField
              label="Last name"
              name="family-name"
              autoComplete="family-name"
              placeholder="Rao"
              required
              value={lastName}
              onChange={(event) => setLastName(event.target.value)}
              error={lastNameError ?? authErrorMessage(errors.fields.lastName)}
            />
          </div>
          <TextField
            label="Work email"
            type="email"
            name="email"
            autoComplete="email"
            placeholder="you@company.com"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            error={authErrorMessage(errors.fields.emailAddress)}
          />
          <NewPasswordField
            label="Password"
            name="new-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            touched={touched}
            error={authErrorMessage(errors.fields.password)}
          />
          <FormError>{failure ?? authErrorMessage(errors.global)}</FormError>
          {/* Clerk's bot protection renders its challenge here when it needs one. */}
          <div id="clerk-captcha" />
          <SubmitButton busy={busy && !google.busy} busyLabel="Creating account…">
            Create account
          </SubmitButton>
        </form>
        <p className="text-center text-xs leading-relaxed text-balance text-muted-foreground">
          We&apos;ll email you a code to confirm the address is yours.
        </p>
      </div>
    </div>
  );
}

/** The code Clerk emailed, which proves the address is theirs. */
function VerifyEmail({
  typedEmail,
  onChangeEmail,
}: {
  typedEmail: string;
  onChangeEmail: () => void;
}) {
  const { signUp, errors, fetchStatus } = useSignUp();
  const finish = useFinishAuth();
  const [code, setCode] = useState("");
  const [failure, setFailure] = useState<string | null>(null);

  async function handleCode(submitted: string) {
    setFailure(null);
    const { error } = await signUp.verifications.verifyEmailCode({ code: submitted });
    if (error) {
      setCode("");
      return setFailure(authErrorMessage(error));
    }
    if (signUp.status === "complete") {
      await signUp.finalize({ navigate: finish });
      return;
    }
    setFailure(
      `Almost there: Clerk still needs ${signUp.missingFields.join(", ") || "another step"}.`,
    );
  }

  return (
    <div className="space-y-8">
      <StepIcon>
        <MailCheckIcon />
      </StepIcon>
      <AuthHeading title="Verify your email">
        Enter the 6-digit code we sent to{" "}
        <span className="font-medium text-foreground">{signUp.emailAddress ?? typedEmail}</span>. It
        expires in 10 minutes.
      </AuthHeading>
      <CodeForm
        code={code}
        onChange={setCode}
        onSubmit={handleCode}
        error={failure ?? authErrorMessage(errors.fields.code ?? errors.global)}
        invalid={Boolean(failure || errors.fields.code)}
        busy={fetchStatus === "fetching"}
        busyLabel="Verifying…"
      >
        Verify email
      </CodeForm>
      <div className="flex items-center justify-between text-sm text-muted-foreground">
        <button
          type="button"
          onClick={onChangeEmail}
          className="inline-flex items-center gap-1.5 hover:text-foreground"
        >
          <ArrowLeftIcon className="size-3.5" /> Change email
        </button>
        <ResendButton
          onResend={async () => {
            const { error } = await signUp.verifications.sendEmailCode();
            setFailure(authErrorMessage(error));
          }}
        />
      </div>
    </div>
  );
}
