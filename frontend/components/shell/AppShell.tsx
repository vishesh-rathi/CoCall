"use client";

import { useAuth, useClerk, useUser } from "@clerk/nextjs";
import {
  ChevronDownIcon,
  LogOutIcon,
  MonitorIcon,
  MoonIcon,
  SunIcon,
  UserRoundCogIcon,
} from "lucide-react";
import Link from "next/link";
import { useTheme } from "next-themes";
import { type ReactNode, useEffect } from "react";

import { BrandLink } from "@/components/shell/Brand";
import { SpeakerAvatar } from "@/components/common/SpeakerAvatar";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { TooltipProvider } from "@/components/ui/tooltip";
import { setSessionRefresher } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Every signed-in page: a slim, translucent top bar with the brand and the account. */
export function AppShell({
  children,
  headerClassName,
  fullBleed = false,
  className,
}: {
  children: ReactNode;
  /** For the page as a whole, such as fitting it to the window at some widths. */
  className?: string;
  /** Extra room on the top bar, to line it up with a page that docks a panel at its side. */
  headerClassName?: string;
  /**
   * For a page with a rail at the window's edge: the bar spans the window, so the brand sits over
   * the rail instead of floating mid-screen on a wide monitor.
   */
  fullBleed?: boolean;
}) {
  const { getToken } = useAuth();

  useEffect(() => {
    // Asking Clerk for a fresh token also renews the session cookie the backend reads.
    setSessionRefresher(() => getToken({ skipCache: true }));
    return () => setSessionRefresher(null);
  }, [getToken]);

  return (
    <TooltipProvider delayDuration={300}>
      <div className={cn("flex min-h-dvh flex-col", className)}>
        <header className="sticky top-0 z-40 border-b border-border/70 bg-background/75 backdrop-blur-xl backdrop-saturate-150">
          <div className={cn("transition-[padding] duration-200 ease-out", headerClassName)}>
            <div
              className={cn(
                "mx-auto flex h-14 w-full items-center justify-between gap-4 px-4 sm:px-6",
                fullBleed ? "lg:pr-6 lg:pl-5" : "max-w-[90rem] lg:px-8",
              )}
            >
              <BrandLink />
              <AccountMenu />
            </div>
          </div>
        </header>
        {children}
      </div>
    </TooltipProvider>
  );
}

const THEMES = [
  { value: "light", label: "Light", icon: SunIcon },
  { value: "dark", label: "Dark", icon: MoonIcon },
  { value: "system", label: "System", icon: MonitorIcon },
];

function AccountMenu() {
  const { user } = useUser();
  const { signOut } = useClerk();
  const name = user?.fullName || user?.primaryEmailAddress?.emailAddress || "Your account";
  const email = user?.primaryEmailAddress?.emailAddress;
  const imageUrl = user?.hasImage ? user.imageUrl : undefined;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          className="group/account h-10 gap-2.5 rounded-full pr-2.5 pl-1 data-[state=open]:bg-muted"
          aria-label="Account"
        >
          <AccountAvatar name={name} imageUrl={imageUrl} />
          <span className="hidden max-w-40 truncate text-sm font-semibold sm:inline">{name}</span>
          <ChevronDownIcon
            className="size-3.5 text-muted-foreground transition-transform duration-200 group-data-[state=open]/account:rotate-180"
            aria-hidden="true"
          />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={8} className="w-72 p-1.5">
        <AccountLabel name={name} email={email} imageUrl={imageUrl} />
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild className="py-2 text-sm">
          <Link href="/account">
            <UserRoundCogIcon />
            Manage account
          </Link>
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <AppearanceChoice />
        <DropdownMenuSeparator />
        <DropdownMenuItem
          variant="destructive"
          className="py-2 text-sm"
          onSelect={() => void signOut({ redirectUrl: "/sign-in" })}
        >
          <LogOutIcon />
          Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

type Account = { name: string; email?: string; imageUrl?: string };

/** Who is signed in, atop the account menu. */
function AccountLabel({ name, email, imageUrl }: Account) {
  return (
    <DropdownMenuLabel className="flex items-center gap-3 px-2 py-2">
      <AccountAvatar name={name} imageUrl={imageUrl} className="size-9" />
      <span className="flex min-w-0 flex-col">
        <span className="truncate text-sm font-medium text-foreground">{name}</span>
        {email && (
          <span className="truncate text-xs font-normal text-muted-foreground">{email}</span>
        )}
      </span>
    </DropdownMenuLabel>
  );
}

function AppearanceChoice() {
  const { theme, setTheme } = useTheme();
  return (
    <>
      <div className="px-2 pt-1.5 pb-1 text-xs font-medium text-muted-foreground">Appearance</div>
      <DropdownMenuRadioGroup
        value={theme}
        onValueChange={setTheme}
        aria-label="Theme"
        className="mx-1 mb-1.5 grid grid-cols-3 gap-1 rounded-lg bg-muted p-1"
      >
        {THEMES.map(({ value, label, icon: Icon }) => (
          <DropdownMenuRadioItem
            key={value}
            value={value}
            // The menu stays open, so the look can be compared.
            onSelect={(event) => event.preventDefault()}
            className={cn(
              "flex cursor-pointer flex-col items-center gap-1 rounded-md py-1.5 text-xs font-medium text-muted-foreground transition-all duration-200 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 active:scale-95",
              theme === value && "bg-card text-brand-ink shadow-sm dark:bg-secondary",
            )}
          >
            <Icon className="size-3.5" />
            {label}
          </DropdownMenuRadioItem>
        ))}
      </DropdownMenuRadioGroup>
    </>
  );
}

function AccountAvatar({
  name,
  imageUrl,
  className,
}: {
  name: string;
  imageUrl?: string;
  className?: string;
}) {
  if (imageUrl) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- Clerk serves and sizes the image.
      <img
        src={imageUrl}
        alt=""
        className={cn("size-7 shrink-0 rounded-full object-cover ring-1 ring-border", className)}
      />
    );
  }
  return <SpeakerAvatar name={name} className={cn("size-8 text-xs", className)} />;
}
