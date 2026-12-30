import type { Metadata } from "next";

import { SignUpContinue } from "@/components/auth/SignUpContinue";

export const metadata: Metadata = { title: "Finish signing up" };

export default function SignUpContinuePage() {
  return <SignUpContinue />;
}
