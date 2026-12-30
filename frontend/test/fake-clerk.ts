import { vi } from "vitest";

type Result = Promise<{ error: unknown }>;
const ok = (): Result => Promise.resolve({ error: null });

/** What the fake Clerk hooks hand out; tests change fields and inspect the spies. */
export const clerk = {
  user: {
    id: "user_asha",
    fullName: "Asha Rao",
    firstName: "Asha",
    hasImage: false,
    imageUrl: "",
    primaryEmailAddress: { emailAddress: "asha@example.com" },
  } as Record<string, unknown> | null,
  signOut: vi.fn(ok),
  getToken: vi.fn(() => Promise.resolve("token")),
  signIn: {
    status: "needs_identifier" as string,
    identifier: null as string | null,
    supportedSecondFactors: [] as { strategy: string }[],
    password: vi.fn(ok),
    create: vi.fn(ok),
    sso: vi.fn(ok),
    finalize: vi.fn(ok),
    reset: vi.fn(ok),
    mfa: { sendEmailCode: vi.fn(ok), verifyEmailCode: vi.fn(ok), verifyTOTP: vi.fn(ok) },
    resetPasswordEmailCode: {
      sendCode: vi.fn(ok),
      verifyCode: vi.fn(ok),
      submitPassword: vi.fn(ok),
    },
  },
  signUp: {
    status: "missing_requirements" as string,
    emailAddress: null as string | null,
    missingFields: [] as string[],
    password: vi.fn(ok),
    update: vi.fn(ok),
    sso: vi.fn(ok),
    finalize: vi.fn(ok),
    verifications: { sendEmailCode: vi.fn(ok), verifyEmailCode: vi.fn(ok) },
  },
};

const noErrors = () => ({ fields: {}, raw: null, global: null });

/** Stands in for @clerk/nextjs; installed for every test in vitest.setup.ts. */
export const fakeClerkModule = {
  useUser: () => ({ user: clerk.user, isLoaded: true }),
  useClerk: () => ({ signOut: clerk.signOut }),
  useAuth: () => ({ getToken: clerk.getToken }),
  useSignIn: () => ({ signIn: clerk.signIn, errors: noErrors(), fetchStatus: "idle" }),
  useSignUp: () => ({ signUp: clerk.signUp, errors: noErrors(), fetchStatus: "idle" }),
  HandleSSOCallback: () => null,
};
