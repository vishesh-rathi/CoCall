"use client";

import { SegmentedControl } from "@/components/common/SegmentedControl";
import type { Script } from "@/lib/api";

const SCRIPTS: { value: Script; label: string; glyph: string; hint: string }[] = [
  { value: "native", label: "Native", glyph: "अ", hint: "Each language in its own script" },
  {
    value: "code_mixed",
    label: "Code-mixed",
    glyph: "Aa",
    hint: "Every word in Latin letters, as Hinglish is typed",
  },
];

/** Which script the Transcript is read in; each option previews its script with a glyph. */
export function ScriptSwitch({
  value,
  onChange,
}: {
  value: Script;
  onChange: (script: Script) => void;
}) {
  return (
    <SegmentedControl
      aria-label="Script"
      value={value}
      onChange={onChange}
      options={SCRIPTS.map(({ value: script, label, glyph, hint }) => ({
        value: script,
        label,
        hint,
        leading: (
          <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-[0.3125rem] bg-current/10 px-1 text-xs leading-none font-bold">
            {glyph}
          </span>
        ),
      }))}
    />
  );
}
