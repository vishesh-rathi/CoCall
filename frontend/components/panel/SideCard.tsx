import type { ReactNode } from "react";

import { useInSidePanel } from "@/components/panel/SidePanel";

/**
 * A titled part of the meeting page's side column: a section of a `SidePanel` tab, divided from
 * the next by a rule, or a card of its own outside one.
 */
export function SideCard({
  title,
  id,
  children,
  aside,
}: {
  title: string;
  id: string;
  children: ReactNode;
  aside?: ReactNode;
}) {
  const inPanel = useInSidePanel();
  return (
    <section
      aria-labelledby={id}
      className={inPanel ? "border-b p-5 last:border-b-0" : "surface rounded-2xl p-5"}
    >
      <div className="mb-4 flex min-h-8 items-center justify-between gap-2">
        <h2 id={id} className="font-display text-[0.9375rem] font-semibold tracking-[-0.01em]">
          {title}
        </h2>
        {aside}
      </div>
      {children}
    </section>
  );
}
