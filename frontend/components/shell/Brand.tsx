import Link from "next/link";

import { cn } from "@/lib/utils";

/** The CoCall mark: three bars of a voice on the brand's orange, drawn rather than borrowed. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={cn("size-7", className)}>
      <defs>
        <linearGradient
          id="cocall-mark"
          x1="0"
          y1="0"
          x2="24"
          y2="24"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor="oklch(0.76 0.16 68)" />
          <stop offset="1" stopColor="oklch(0.58 0.2 34)" />
        </linearGradient>
      </defs>
      <rect width="24" height="24" rx="7" fill="url(#cocall-mark)" />
      <rect width="24" height="12" rx="7" fill="white" opacity="0.08" />
      <rect className="brand-bar" x="6.4" y="9.2" width="2.4" height="5.6" rx="1.2" fill="white" />
      <rect
        className="brand-bar"
        x="10.8"
        y="5.8"
        width="2.4"
        height="12.4"
        rx="1.2"
        fill="white"
      />
      <rect
        className="brand-bar"
        x="15.2"
        y="7.8"
        width="2.4"
        height="8.4"
        rx="1.2"
        fill="white"
        opacity="0.85"
      />
    </svg>
  );
}

export function BrandLink({ className }: { className?: string }) {
  return (
    <Link
      href="/"
      aria-label="CoCall home"
      className={cn(
        "group/brand flex items-center gap-2.5 rounded-lg text-[1.0625rem] font-semibold tracking-[-0.02em] outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
        className,
      )}
    >
      <BrandMark />
      CoCall
    </Link>
  );
}
