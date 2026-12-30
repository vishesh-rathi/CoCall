"use client";

import {
  createContext,
  type KeyboardEvent,
  type ReactNode,
  useContext,
  useId,
  useRef,
} from "react";

import { cn } from "@/lib/utils";

type SidePanelTab = {
  id: string;
  label: string;
  /** Beside the label: a count, or a sign that something is in progress or new. */
  badge?: ReactNode;
  content: ReactNode;
};

type Props = {
  tabs: SidePanelTab[];
  value: string;
  onValueChange: (id: string) => void;
  className?: string;
};

/** Whether a `SideCard` sits in a `SidePanel` tab, as a section, or stands as a card of its own. */
const InPanel = createContext(false);

export const useInSidePanel = () => useContext(InPanel);

/**
 * The meeting page's side column as one card of tabs, each scrolling on its own under a tab bar
 * that stays put: whatever grows in one tab never pushes another tab's content out of reach.
 * Every tab stays mounted while hidden, so an upload or a half-written form survives a switch.
 * Arrow keys, Home and End move between tabs, as a tablist does.
 */
export function SidePanel({ tabs, value, onValueChange, className }: Props) {
  const id = useId();
  const buttons = useRef(new Map<string, HTMLButtonElement>());

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const index = tabs.findIndex((tab) => tab.id === value);
    const next = {
      ArrowRight: index + 1,
      ArrowLeft: index - 1,
      Home: 0,
      End: tabs.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const tab = tabs[(next + tabs.length) % tabs.length];
    if (!tab) return;
    choose(tab.id);
    buttons.current.get(tab.id)?.focus();
  }

  /** Selects a tab, scrolled into view where the row of tabs overflows (on narrow screens). */
  function choose(tabId: string) {
    onValueChange(tabId);
    buttons.current.get(tabId)?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }

  return (
    <section className={cn("surface flex min-h-0 flex-col overflow-hidden rounded-2xl", className)}>
      <div
        role="tablist"
        aria-label="Meeting panel"
        aria-orientation="horizontal"
        onKeyDown={handleKeyDown}
        className="flex shrink-0 scrollbar-none gap-0.5 overflow-x-auto border-b px-2"
      >
        {tabs.map((tab) => {
          const selected = tab.id === value;
          return (
            <button
              key={tab.id}
              ref={(button) => {
                if (button) buttons.current.set(tab.id, button);
                else buttons.current.delete(tab.id);
              }}
              type="button"
              role="tab"
              id={`${id}-${tab.id}-tab`}
              aria-selected={selected}
              aria-controls={`${id}-${tab.id}-panel`}
              tabIndex={selected ? 0 : -1}
              onClick={() => choose(tab.id)}
              className={cn(
                "relative flex h-11 shrink-0 items-center gap-1.5 rounded-t-md px-2 text-[0.8125rem] font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset",
                "after:absolute after:inset-x-2 after:bottom-0 after:h-0.5 after:rounded-full after:transition-colors",
                selected
                  ? "text-foreground after:bg-foreground"
                  : "text-muted-foreground after:bg-transparent hover:text-foreground",
              )}
            >
              {tab.label}
              {tab.badge}
            </button>
          );
        })}
      </div>
      <InPanel.Provider value={true}>
        {tabs.map((tab) => (
          <div
            key={tab.id}
            role="tabpanel"
            id={`${id}-${tab.id}-panel`}
            aria-labelledby={`${id}-${tab.id}-tab`}
            hidden={tab.id !== value}
            className="scrollbar-slim min-h-0 flex-auto overflow-y-auto overscroll-contain"
          >
            {tab.content}
          </div>
        ))}
      </InPanel.Provider>
    </section>
  );
}

/** A count beside a tab's label; `tone="attention"` for what is new and unread. */
export function TabCount({
  children,
  tone = "neutral",
  label,
}: {
  children: ReactNode;
  tone?: "neutral" | "attention";
  /** What the count means, for screen readers ("3 new"). */
  label: string;
}) {
  return (
    <span
      aria-label={label}
      className={cn(
        "tabular grid h-[1.125rem] min-w-[1.125rem] place-items-center rounded-full px-1.5 text-[0.6875rem] leading-none font-semibold",
        tone === "attention"
          ? "bg-warning/25 text-[oklch(0.45_0.12_60)] dark:text-warning"
          : "bg-muted text-muted-foreground",
      )}
    >
      {children}
    </span>
  );
}
