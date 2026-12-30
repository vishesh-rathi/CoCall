import { ChevronLeftIcon } from "lucide-react";
import Link from "next/link";

/** The way back, above a page's title. */
export function BackLink({ href, children }: { href: string; children: string }) {
  return (
    <Link
      href={href}
      className="-ml-1 inline-flex items-center gap-1 rounded-md px-1 py-0.5 text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <ChevronLeftIcon className="size-4" aria-hidden="true" />
      {children}
    </Link>
  );
}
