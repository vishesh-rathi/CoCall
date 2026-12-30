import type { Platform } from "@/lib/api";
import { PLATFORM_LABELS } from "@/lib/meeting";
import { cn } from "@/lib/utils";

const SIZE = {
  md: "size-10 rounded-[0.625rem] [&_svg]:size-[1.375rem]",
  lg: "size-12 rounded-xl [&_svg]:size-7",
};

/** The platform's logo on a quiet tile, so a meeting reads as Meet, Zoom or Teams at a glance. */
export function PlatformMark({
  platform,
  size = "md",
  className,
}: {
  platform: Platform;
  size?: keyof typeof SIZE;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "flex shrink-0 items-center justify-center bg-card shadow-[inset_0_0_0_1px_var(--border)] dark:bg-white/[0.06]",
        SIZE[size],
        className,
      )}
      title={PLATFORM_LABELS[platform]}
    >
      <PlatformLogo platform={platform} />
    </span>
  );
}

/** The platform's own mark, drawn in its brand colours. */
export function PlatformLogo({ platform, className }: { platform: Platform; className?: string }) {
  const Logo = LOGOS[platform];
  return <Logo className={className} />;
}

const LOGOS: Record<Platform, (props: { className?: string }) => React.JSX.Element> = {
  google_meet: GoogleMeetLogo,
  zoom: ZoomLogo,
  teams: TeamsLogo,
};

function GoogleMeetLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className}>
      {/* The lens. */}
      <path fill="#00832D" d="M15.5 9.6 19.9 6c.5-.4 1.1 0 1.1.6v10.8c0 .6-.6 1-1.1.6l-4.4-3.6Z" />
      {/* The body, in Google's four colours. */}
      <path fill="#FFBA00" d="M7.3 5h6.5c.9 0 1.7.8 1.7 1.7V12H7.3Z" />
      <path fill="#00AC47" d="M7.3 12h8.2v5.3c0 .9-.8 1.7-1.7 1.7H7.3Z" />
      <path fill="#2684FC" d="M3 9.3h4.3v5.4H3Z" />
      <path fill="#0066DA" d="M3 14.7h4.3V19H4.7c-.9 0-1.7-.8-1.7-1.7Z" />
      <path fill="#EA4335" d="M7.3 5v4.3H3Z" />
    </svg>
  );
}

function ZoomLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className}>
      <rect width="24" height="24" rx="6" fill="#0B5CFF" />
      <path
        fill="#fff"
        d="M5 9.2c0-.7.5-1.2 1.2-1.2h6.6c1.3 0 2.4 1.1 2.4 2.4v4.4c0 .7-.5 1.2-1.2 1.2H7.4C6.1 16 5 14.9 5 13.6Zm11.2 1.4 2.3-1.7c.4-.3.9 0 .9.5v5.2c0 .5-.5.8-.9.5l-2.3-1.7Z"
      />
    </svg>
  );
}

function TeamsLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className}>
      <circle cx="18.2" cy="6.6" r="2.4" fill="#7B83EB" />
      <rect x="14" y="10" width="8.5" height="8" rx="2.2" fill="#7B83EB" />
      <rect x="1.5" y="5" width="13.5" height="14" rx="2.2" fill="#5059C9" />
      <path fill="#fff" d="M5 8.5h6.5v1.8H9.1v6.2H7.4v-6.2H5Z" />
    </svg>
  );
}
