import { SignIn } from "@/components/SignIn";

type Props = { searchParams: Promise<{ error?: string | string[] }> };

export default async function SignInPage({ searchParams }: Props) {
  const { error } = await searchParams;
  return (
    <SignIn
      error={typeof error === "string" ? error : null}
      // The backend refuses the shortcut outside APP_ENV=development regardless (ADR 0007).
      showDevSignIn={process.env.NODE_ENV === "development"}
    />
  );
}
