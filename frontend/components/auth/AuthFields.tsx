"use client";

import { CheckIcon, CircleAlertIcon, EyeIcon, EyeOffIcon } from "lucide-react";
import {
  type ClipboardEvent,
  type ComponentProps,
  type KeyboardEvent,
  type ReactNode,
  useId,
  useRef,
  useEffect,
  useState,
} from "react";

import { BusyButton } from "@/components/common/BusyButton";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { meetsPasswordRules, PASSWORD_RULE, passwordStrength } from "@/lib/auth";
import { cn } from "@/lib/utils";

/** The title block of each auth step. */
export function AuthHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="space-y-2">
      <h1 className="font-display text-[1.875rem] leading-[1.1] font-semibold tracking-[-0.03em]">
        {title}
      </h1>
      {children && (
        <div className="text-[0.9375rem] leading-relaxed text-muted-foreground">{children}</div>
      )}
    </div>
  );
}

// Placeholders stay at 4.5:1 or better on the card, in both themes.
const inputClass =
  "h-11 w-full min-w-0 rounded-[0.625rem] border border-input bg-card px-3.5 text-[0.9375rem] shadow-[0_1px_2px_oklch(0.35_0.06_50/4%)] transition-[border-color,box-shadow] outline-none placeholder:text-muted-foreground/90 hover:border-foreground/20 focus-visible:border-ring focus-visible:ring-4 focus-visible:ring-ring/15 disabled:opacity-60 aria-invalid:border-destructive/70 aria-invalid:ring-destructive/15 dark:bg-input/20";

type FieldProps = Omit<ComponentProps<"input">, "id"> & {
  label: string;
  error?: string | null;
  hint?: ReactNode;
  trailing?: ReactNode;
  labelAside?: ReactNode;
};

/** A labelled input with its error beneath, wired for screen readers. */
export function TextField({
  label,
  error,
  hint,
  trailing,
  labelAside,
  className,
  ...input
}: FieldProps) {
  const id = useId();
  const described = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={id} className="text-sm font-medium">
          {label}
        </label>
        {labelAside}
      </div>
      <div className="relative">
        <input
          id={id}
          aria-invalid={error ? true : undefined}
          aria-describedby={described}
          className={cn(inputClass, trailing && "pr-11", className)}
          {...input}
        />
        {trailing && <div className="absolute inset-y-0 right-1 flex items-center">{trailing}</div>}
      </div>
      {error ? (
        <p
          id={`${id}-error`}
          className="flex items-start gap-1.5 text-[0.8125rem] text-destructive"
        >
          <CircleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          {error}
        </p>
      ) : (
        hint && (
          <div id={`${id}-hint`} className="text-[0.8125rem] text-muted-foreground">
            {hint}
          </div>
        )
      )}
    </div>
  );
}

/**
 * A password input with a show/hide control. Toggling keeps the cursor in the field where it was,
 * so typing carries on, and the browser's own reveal button is hidden so there's only one.
 */
export function PasswordField(props: Omit<FieldProps, "type" | "trailing">) {
  const [visible, setVisible] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  function toggle() {
    const field = input.current;
    const caret = field ? ([field.selectionStart, field.selectionEnd] as const) : null;
    setVisible((shown) => !shown);
    // Switching the type resets the caret in some browsers; put it back once React has rendered.
    requestAnimationFrame(() => {
      if (!field || document.activeElement !== field || !caret) return;
      field.setSelectionRange(caret[0], caret[1]);
    });
  }

  return (
    <TextField
      {...props}
      ref={input}
      type={visible ? "text" : "password"}
      trailing={
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-9 text-muted-foreground hover:text-foreground"
          aria-label={visible ? "Hide password" : "Show password"}
          aria-pressed={visible}
          // Keep focus in the field: a click on the button mustn't blur it mid-typing.
          onMouseDown={(event) => event.preventDefault()}
          onClick={toggle}
        >
          {visible ? <EyeOffIcon /> : <EyeIcon />}
        </Button>
      }
    />
  );
}

/** A password being chosen, with its rules; `touched` once it was submitted, so they can fail. */
export function NewPasswordField({
  touched,
  error,
  ...props
}: ComponentProps<typeof PasswordField> & { value: string; touched: boolean }) {
  const refused = touched && !meetsPasswordRules(props.value);
  return (
    <div className="space-y-3">
      <PasswordField
        autoComplete="new-password"
        required
        error={refused ? "Your password doesn't meet every rule yet." : error}
        {...props}
      />
      <PasswordChecklist password={props.value} />
    </div>
  );
}

const STRENGTH_COLOURS = ["bg-muted", "bg-destructive", "bg-warning", "bg-brand", "bg-success"];

/** A strength meter and the checklist of rules, ticking off as they're met. */
function PasswordChecklist({ password }: { password: string }) {
  const strength = passwordStrength(password);
  const met = meetsPasswordRules(password);
  return (
    <div className="space-y-3 rounded-xl border bg-faint p-3.5" aria-live="polite">
      <div className="flex items-center gap-3">
        <div className="grid flex-1 grid-cols-4 gap-1.5" aria-hidden="true">
          {[1, 2, 3, 4].map((step) => (
            <span
              key={step}
              className={cn(
                "h-1 rounded-full transition-colors duration-300",
                strength.score >= step ? STRENGTH_COLOURS[strength.score] : "bg-muted",
              )}
            />
          ))}
        </div>
        <span className="w-12 text-right text-xs font-medium text-muted-foreground">
          {strength.label && <span className="sr-only">Password strength: </span>}
          {strength.label}
        </span>
      </div>
      <ul className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5">
        <li
          className={cn(
            "flex items-center gap-2 text-[0.8125rem] transition-colors",
            met ? "text-foreground" : "text-muted-foreground",
          )}
        >
          <span
            className={cn(
              "flex size-4 shrink-0 items-center justify-center rounded-full border transition-all duration-200",
              met ? "border-success bg-success text-white" : "border-input",
            )}
            aria-hidden="true"
          >
            {met && <CheckIcon className="size-2.5" strokeWidth={3.5} />}
          </span>
          {PASSWORD_RULE}
          <span className="sr-only">{met ? "(met)" : "(not met)"}</span>
        </li>
        <li className="text-xs text-muted-foreground">
          Passwords leaked in known breaches are refused
        </li>
      </ul>
    </div>
  );
}

const CODE_LENGTH = 6;

/** Six boxes for a one-time code: type, paste or let the OS fill it in. */
function CodeInput({
  value,
  onChange,
  onComplete,
  invalid,
  disabled,
  label = "Verification code",
}: {
  value: string;
  onChange: (code: string) => void;
  onComplete?: (code: string) => void;
  invalid?: boolean;
  disabled?: boolean;
  label?: string;
}) {
  const boxes = useRef<(HTMLInputElement | null)[]>([]);
  const digits = Array.from({ length: CODE_LENGTH }, (_, index) => value[index] ?? "");

  function set(code: string) {
    const clean = code.replace(/\D/g, "").slice(0, CODE_LENGTH);
    onChange(clean);
    if (clean.length === CODE_LENGTH) onComplete?.(clean);
    return clean;
  }

  function handleInput(index: number, typed: string) {
    const incoming = typed.replace(/\D/g, "");
    if (!incoming) return;
    // A one-time-code autofill or fast typing can deliver several digits into one box.
    const next = set(value.slice(0, index) + incoming + value.slice(index + incoming.length));
    boxes.current[Math.min(next.length, CODE_LENGTH - 1)]?.focus();
  }

  function handleKeyDown(index: number, event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Backspace") {
      event.preventDefault();
      const at = digits[index] ? index : Math.max(0, index - 1);
      set(value.slice(0, at) + value.slice(at + 1));
      boxes.current[at]?.focus();
    } else if (event.key === "ArrowLeft") {
      boxes.current[Math.max(0, index - 1)]?.focus();
    } else if (event.key === "ArrowRight") {
      boxes.current[Math.min(CODE_LENGTH - 1, index + 1)]?.focus();
    }
  }

  function handlePaste(event: ClipboardEvent<HTMLInputElement>) {
    event.preventDefault();
    const next = set(event.clipboardData.getData("text"));
    boxes.current[Math.min(next.length, CODE_LENGTH - 1)]?.focus();
  }

  return (
    <div role="group" aria-label={label} className="flex justify-between gap-2 sm:gap-2.5">
      {digits.map((digit, index) => (
        <input
          key={index}
          ref={(element) => {
            boxes.current[index] = element;
          }}
          value={digit}
          inputMode="numeric"
          autoComplete={index === 0 ? "one-time-code" : "off"}
          aria-label={`Digit ${index + 1} of ${CODE_LENGTH}`}
          aria-invalid={invalid || undefined}
          disabled={disabled}
          autoFocus={index === 0}
          onChange={(event) => handleInput(index, event.target.value)}
          onKeyDown={(event) => handleKeyDown(index, event)}
          onPaste={handlePaste}
          onFocus={(event) => event.target.select()}
          className={cn(
            inputClass,
            "tabular h-14 w-full max-w-14 px-0 text-center font-mono text-xl font-semibold caret-brand",
            digit && "border-foreground/25",
          )}
        />
      ))}
    </div>
  );
}

export function SubmitButton(props: ComponentProps<typeof BusyButton>) {
  return (
    <BusyButton
      type="submit"
      className="h-11 w-full rounded-[0.625rem] text-[0.9375rem] shadow-[0_1px_2px_oklch(0.35_0.06_50/12%),inset_0_1px_0_oklch(1_0_0/12%)]"
      {...props}
    />
  );
}

/** The code step of a form: the boxes, sent once full or by its button, named by `children`. */
export function CodeForm({
  code,
  onChange,
  onSubmit,
  error,
  invalid,
  busy,
  busyLabel,
  children,
}: {
  code: string;
  onChange: (code: string) => void;
  onSubmit: (code: string) => Promise<void>;
  error: string | null;
  invalid: boolean;
  busy: boolean;
  busyLabel: string;
  children: string;
}) {
  return (
    <form
      className="space-y-5"
      onSubmit={(event) => {
        event.preventDefault();
        void onSubmit(code);
      }}
    >
      <CodeInput
        value={code}
        onChange={onChange}
        onComplete={(full) => void onSubmit(full)}
        invalid={invalid}
        disabled={busy}
      />
      <FormError>{error}</FormError>
      <SubmitButton busy={busy} busyLabel={busyLabel} disabled={code.length < CODE_LENGTH}>
        {children}
      </SubmitButton>
    </form>
  );
}

export function FormError({ children }: { children: ReactNode }) {
  if (!children) return null;
  return (
    <div
      role="alert"
      className="flex animate-rise items-start gap-2.5 rounded-xl border border-destructive/25 bg-destructive/[0.06] px-3.5 py-3 text-sm text-destructive"
    >
      <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <div>{children}</div>
    </div>
  );
}

export function OrDivider() {
  return (
    <div className="flex items-center gap-3 text-xs font-medium tracking-wide text-muted-foreground/90 uppercase">
      <span className="h-px flex-1 bg-border" />
      or
      <span className="h-px flex-1 bg-border" />
    </div>
  );
}

export function GoogleButton({
  busy,
  onClick,
  children,
}: {
  busy: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <Button
      type="button"
      variant="outline"
      disabled={busy}
      onClick={onClick}
      className="h-11 w-full rounded-[0.625rem] bg-card text-[0.9375rem] shadow-[0_1px_2px_oklch(0.35_0.06_50/5%)] hover:bg-faint"
    >
      {busy ? <Spinner data-icon="inline-start" /> : <GoogleLogo />}
      {children}
    </Button>
  );
}

function GoogleLogo() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className="size-[1.125rem]">
      <path
        fill="#4285F4"
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.77h3.57c2.08-1.92 3.27-4.74 3.27-8.1z"
      />
      <path
        fill="#34A853"
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23z"
      />
      <path
        fill="#FBBC05"
        d="M5.84 14.1A6.6 6.6 0 0 1 5.5 12c0-.73.13-1.44.34-2.1V7.07H2.18A11 11 0 0 0 1 12c0 1.78.43 3.45 1.18 4.93l3.66-2.84z"
      />
      <path
        fill="#EA4335"
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15A10.95 10.95 0 0 0 12 1 11 11 0 0 0 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
      />
    </svg>
  );
}

/** "Resend code" with a cooldown, so people aren't tempted to hammer it. */
export function ResendButton({ onResend }: { onResend: () => Promise<void> }) {
  const [cooldown, setCooldown] = useState(0);
  const [sending, setSending] = useState(false);

  async function resend() {
    setSending(true);
    try {
      await onResend();
    } finally {
      setSending(false);
    }
    setCooldown(30);
  }

  useEffect(() => {
    if (cooldown === 0) return;
    const timer = setTimeout(() => setCooldown(cooldown - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  return (
    <button
      type="button"
      onClick={resend}
      disabled={sending || cooldown > 0}
      className="font-medium text-foreground underline-offset-4 hover:underline disabled:cursor-pointer disabled:text-muted-foreground disabled:no-underline"
    >
      {sending ? "Sending…" : cooldown > 0 ? `Resend in ${cooldown}s` : "Resend code"}
    </button>
  );
}

/** The icon tile above a verification step. */
export function StepIcon({ children }: { children: ReactNode }) {
  return (
    <div className="flex size-12 items-center justify-center rounded-2xl border bg-card text-foreground shadow-[0_1px_2px_oklch(0.35_0.06_50/6%)] [&_svg]:size-5">
      {children}
    </div>
  );
}
