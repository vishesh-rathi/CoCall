import type { CSSProperties, ReactNode } from "react";

import { speakerHue } from "@/components/common/SpeakerAvatar";
import { cn } from "@/lib/utils";

// Fixed hues for the languages CoCall hears most, so each keeps one colour across the app.
const LANGUAGE_HUES: Record<string, number> = {
  Hindi: 45,
  English: 245,
  Gujarati: 150,
  Marathi: 75,
  Tamil: 330,
  Telugu: 290,
  Kannada: 200,
  Malayalam: 120,
  Bengali: 15,
  Punjabi: 95,
  Odia: 180,
};

export const languageHue = (language: string) => LANGUAGE_HUES[language] ?? speakerHue(language);

/** A small coloured label; the hue picks its colour and the chip keeps it readable in both themes. */
export function Tag({
  hue,
  children,
  className,
}: {
  hue: number;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      style={{ "--hue": hue } as CSSProperties}
      className={cn(
        "chip inline-flex h-[1.375rem] items-center rounded-full px-2 text-xs font-medium whitespace-nowrap",
        className,
      )}
    >
      {children}
    </span>
  );
}
