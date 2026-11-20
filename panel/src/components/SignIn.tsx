"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { devSignIn, GOOGLE_SIGN_IN_URL } from "@/lib/api";

const ERROR_MESSAGES: Record<string, string> = {
  google: "Google sign-in didn't work. Please try again.",
};

type Props = { error: string | null; showDevSignIn: boolean };

export function SignIn({ error, showDevSignIn }: Props) {
  return (
    <main className="page narrow">
      <h1>CoCall</h1>
      <p className="muted">Sign in to send CoCall to your meetings and see their Transcripts.</p>
      {error && (
        <p role="alert" className="error">
          {ERROR_MESSAGES[error] ?? "Sign-in didn't work. Please try again."}
        </p>
      )}
      {/* A full navigation, not a fetch: the backend redirects the browser to Google. */}
      <a className="button" href={GOOGLE_SIGN_IN_URL}>
        Sign in with Google
      </a>
      {showDevSignIn && <DevSignIn />}
    </main>
  );
}

function DevSignIn() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [failure, setFailure] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await devSignIn(email, name);
      router.replace("/");
    } catch (error) {
      setFailure(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <form className="dev-sign-in" onSubmit={handleSubmit}>
      <h2>Development only</h2>
      <label htmlFor="dev-email">Email</label>
      <input
        id="dev-email"
        type="email"
        required
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />
      <label htmlFor="dev-name">Name</label>
      <input
        id="dev-name"
        required
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <button type="submit">Development sign-in</button>
      {failure && (
        <p role="alert" className="error">
          {failure}
        </p>
      )}
    </form>
  );
}
