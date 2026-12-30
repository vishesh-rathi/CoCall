// Plain helpers for the sign-in and sign-up forms; Clerk itself is reached only from components.

/**
 * The one rule every new password must meet. It mirrors the Clerk instance's password settings
 * (minimum length only; Clerk also rejects passwords found in known breaches, which only it can
 * check), so change both together.
 */
const PASSWORD_MIN_LENGTH = 15;

export const PASSWORD_RULE = `At least ${PASSWORD_MIN_LENGTH} characters`;

/** Counts characters, not UTF-16 units, as Clerk does. */
export const meetsPasswordRules = (password: string) => [...password].length >= PASSWORD_MIN_LENGTH;

export type PasswordStrength = { score: 0 | 1 | 2 | 3 | 4; label: string };

/**
 * How strong a password looks. Only the length is enforced; past it, more length and a mix of
 * letters, numbers and symbols earn credit, and long runs of one character lose it.
 */
export function passwordStrength(password: string): PasswordStrength {
  if (!password) return { score: 0, label: "" };
  const length = [...password].length;
  if (length < PASSWORD_MIN_LENGTH) {
    // Stryker disable next-line EqualityOperator: a length is whole, so `<=` 7.5 is the same as `<`.
    return length < PASSWORD_MIN_LENGTH / 2 ? WEAK : FAIR;
  }
  const variety = [/\p{Ll}/u, /\p{Lu}/u, /\p{N}/u, /[^\p{L}\p{N}]/u].filter((kind) =>
    kind.test(password),
  ).length;
  const repetitive = /(.)\1{3,}/u.test(password);
  const credit = (length >= PASSWORD_MIN_LENGTH + 5 ? 1 : 0) + (variety >= 3 ? 1 : 0);
  return credit >= 1 && !repetitive ? STRONG : GOOD;
}

const WEAK: PasswordStrength = { score: 1, label: "Weak" };
const FAIR: PasswordStrength = { score: 2, label: "Fair" };
const GOOD: PasswordStrength = { score: 3, label: "Good" };
const STRONG: PasswordStrength = { score: 4, label: "Strong" };

/** A link to another auth page that keeps where the person was headed. */
export function withRedirect(path: string, searchParams: URLSearchParams): string {
  const redirect = searchParams.get("redirect_url");
  return redirect ? `${path}?redirect_url=${encodeURIComponent(safeRedirect(redirect))}` : path;
}

/** Where to go after signing in: a path on this site only, never another origin. */
export function safeRedirect(target: string | null | undefined): string {
  if (!target) return "/";
  // Browsers drop tabs and newlines from URLs, so "/\t/evil.example" would become "//evil.example".
  const path = target.replace(/[\t\n\r]/g, "");
  if (!path.startsWith("/") || path.startsWith("//") || path.startsWith("/\\")) return "/";
  return path;
}

type ErrorLike = { code?: string; message?: string; longMessage?: string };

const FRIENDLY: Record<string, string> = {
  form_identifier_not_found: "We couldn't find an account with that email.",
  form_password_incorrect: "That password isn't right. Try again or reset it.",
  form_password_pwned:
    "This password has appeared in a data breach. Please choose a different one.",
  form_password_length_too_short: `Use at least ${PASSWORD_MIN_LENGTH} characters.`,
  form_password_not_strong_enough: "Choose a stronger password.",
  form_param_nil: "Fill in every field.",
  form_identifier_exists: "An account with this email already exists. Sign in instead.",
  form_code_incorrect: "That code isn't right. Check the email and try again.",
  verification_expired: "That code has expired. Send a new one.",
  verification_failed: "Too many attempts. Send a new code and try again.",
  too_many_requests: "Too many attempts. Wait a moment and try again.",
  strategy_for_user_invalid: "This account signs in with Google. Use Continue with Google.",
  form_param_format_invalid: "Check the format and try again.",
  session_exists: "You're already signed in.",
  identifier_already_signed_in: "You're already signed in.",
};

/** One readable sentence for a Clerk error, preferring our wording for the common ones. */
export function authErrorMessage(error: unknown): string | null {
  if (!error) return null;
  const first = Array.isArray(error) ? (error[0] as unknown) : error;
  if (!first || typeof first !== "object") return String(first);
  const { code, message, longMessage } = first as ErrorLike;
  if (code && FRIENDLY[code]) return FRIENDLY[code];
  return longMessage || message || "Something went wrong. Please try again.";
}
