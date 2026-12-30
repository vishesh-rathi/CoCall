"use client";

import { useSignUp } from "@clerk/nextjs";
import { UserRoundIcon } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useState } from "react";

import {
  AuthHeading,
  FormError,
  StepIcon,
  SubmitButton,
  TextField,
} from "@/components/auth/AuthFields";
import { useFinishAuth } from "@/hooks/useFinishAuth";
import { authErrorMessage } from "@/lib/auth";

/** After Google, whatever Clerk still needs: in practice, a first or last name Google didn't share. */
export function SignUpContinue() {
  const { signUp, errors, fetchStatus } = useSignUp();
  const finish = useFinishAuth();
  // Start from whatever Google did share, so only the gap needs filling.
  const [firstName, setFirstName] = useState(signUp.firstName ?? "");
  const [lastName, setLastName] = useState(signUp.lastName ?? "");
  const [failure, setFailure] = useState<string | null>(null);
  const busy = fetchStatus === "fetching";

  if (signUp.status !== "missing_requirements") {
    return (
      <div className="space-y-6">
        <AuthHeading title="Nothing to finish here">
          This sign-up has expired or is already complete.
        </AuthHeading>
        <Link href="/sign-up" className="text-sm font-medium underline-offset-4 hover:underline">
          Start again
        </Link>
      </div>
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFailure(null);
    const { error } = await signUp.update({
      firstName: firstName.trim(),
      lastName: lastName.trim(),
    });
    if (error) return;
    if (signUp.status === "complete") await signUp.finalize({ navigate: finish });
    else setFailure(`Clerk still needs: ${signUp.missingFields.join(", ")}.`);
  }

  return (
    <div className="space-y-8">
      <StepIcon>
        <UserRoundIcon />
      </StepIcon>
      <AuthHeading title="One last thing">
        What should we call you? Your name appears on Transcripts you share.
      </AuthHeading>
      <form onSubmit={handleSubmit} className="space-y-5">
        <div className="grid gap-5 sm:grid-cols-2 sm:gap-3">
          <TextField
            label="First name"
            autoComplete="given-name"
            autoFocus={!firstName}
            required
            value={firstName}
            onChange={(event) => setFirstName(event.target.value)}
            error={authErrorMessage(errors.fields.firstName)}
          />
          <TextField
            label="Last name"
            autoComplete="family-name"
            autoFocus={Boolean(firstName) && !lastName}
            required
            value={lastName}
            onChange={(event) => setLastName(event.target.value)}
            error={authErrorMessage(errors.fields.lastName)}
          />
        </div>
        <FormError>{failure ?? authErrorMessage(errors.global)}</FormError>
        <div id="clerk-captcha" />
        <SubmitButton busy={busy} busyLabel="Finishing…">
          Continue to CoCall
        </SubmitButton>
      </form>
    </div>
  );
}
