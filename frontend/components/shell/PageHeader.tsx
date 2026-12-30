import type { ReactNode } from "react";

type Props = {
  title: ReactNode;
  description?: ReactNode;
  eyebrow?: ReactNode;
};

/** The title block every page opens with: what this is, and what you can do here. */
export function PageHeader({ title, description, eyebrow }: Props) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0 space-y-2">
        {eyebrow}
        <h1 className="font-display text-[1.875rem] leading-[1.1] font-semibold tracking-[-0.03em] sm:text-[2.25rem]">
          {title}
        </h1>
        {description && (
          <div className="max-w-2xl text-[0.9375rem] leading-relaxed text-pretty text-muted-foreground sm:text-base">
            {description}
          </div>
        )}
      </div>
    </div>
  );
}
