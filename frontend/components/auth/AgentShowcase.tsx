"use client";

import {
  CircleAlertIcon,
  LanguagesIcon,
  LockIcon,
  MessageSquareTextIcon,
  ShieldCheckIcon,
  SparklesIcon,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";

import { PlatformLogo } from "@/components/common/PlatformMark";
import { SpeakerAvatar } from "@/components/common/SpeakerAvatar";
import { languageHue, Tag } from "@/components/common/Tag";
import { cn } from "@/lib/utils";

const STEP_MS = 2200;
/** How many beats the made-up call has before it starts over. */
const BEATS = 6;

const CAPABILITIES = [
  {
    icon: LanguagesIcon,
    title: "Live Transcript",
    text: "Every speaker, in English, all major Indic languages",
  },
  {
    icon: MessageSquareTextIcon,
    title: "Answers in the chat",
    text: "Anyone in the call can ask @CoCall",
  },
  {
    icon: ShieldCheckIcon,
    title: "Private Corrections",
    text: "Claims checked against your Materials",
  },
  {
    icon: SparklesIcon,
    title: "Ask, just for you",
    text: "A private chat about the call so far",
  },
];

/**
 * A looping, made-up sales call beside the sign-in form, showing the Agent doing several things
 * at once: transcribing, answering in the meeting's chat, and quietly flagging a wrong number.
 * Drawn in the theme's own colours, so it sits as softly in light mode as in dark.
 */
export function AgentShowcase() {
  const [beat, setBeat] = useState(BEATS);

  useEffect(() => {
    // With reduced motion the whole call shows at once and the loop never starts.
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const start = setTimeout(() => setBeat(1), 0);
    const timer = setInterval(() => setBeat((at) => (at >= BEATS + 1 ? 1 : at + 1)), STEP_MS);
    return () => {
      clearTimeout(start);
      clearInterval(timer);
    };
  }, []);

  const shows = (from: number) => beat >= from;

  return (
    <div className="mx-auto w-full max-w-[46rem]">
      <div className="stagger max-w-xl space-y-5">
        <p className="inline-flex items-center gap-2.5 rounded-full border bg-card/70 py-1 pr-3.5 pl-1.5 text-xs font-medium text-foreground/75 shadow-[0_1px_2px_oklch(0.35_0.06_50/0.06)] backdrop-blur">
          <span className="flex -space-x-1">
            {(["google_meet", "zoom", "teams"] as const).map((platform) => (
              <span
                key={platform}
                className="grid size-6 place-items-center rounded-full bg-card ring-2 ring-background"
              >
                <PlatformLogo platform={platform} className="size-3.5" />
              </span>
            ))}
          </span>
          Joins Google Meet, Zoom and Teams
        </p>
        <h2 className="font-display text-[2.625rem] leading-[1.06] font-semibold tracking-[-0.035em] text-balance xl:text-[3.25rem]">
          Your AI teammate,{" "}
          <span className="bg-linear-to-r from-brand-ink to-[oklch(0.6_0.2_22)] box-decoration-clone bg-clip-text text-transparent dark:from-[oklch(0.84_0.13_70)] dark:to-[oklch(0.74_0.17_30)]">
            in every sales call.
          </span>
        </h2>
        <p className="max-w-lg text-[1.0625rem] leading-relaxed text-pretty text-muted-foreground">
          CoCall joins the call beside you and does several jobs at once: it follows every speaker,
          answers questions and quietly checks what&apos;s said.
        </p>
      </div>

      <div className="relative mt-12 grid gap-4 xl:grid-cols-[minmax(0,1fr)_15rem]">
        <Window>
          <ol className="space-y-5 px-5 py-5 xl:pr-14">
            <Line
              shown={shows(1)}
              speaker="Priya Nair"
              language="Hinglish"
              text="Toh standard plan ₹1,500 per seat per month pe aata hai."
              flagged={shows(2)}
            />
            <Line
              shown={shows(3)}
              speaker="Daniel Ortiz"
              language="English"
              text="@CoCall what's included in onboarding?"
            />
            <Line
              shown={shows(5)}
              speaker="Kiran Patel"
              language="Gujarati"
              text="હું આવતા અઠવાડિયે proposal મોકલી દઈશ."
            />
          </ol>
        </Window>

        <div className="relative z-10 grid content-start gap-4 xl:-ml-12 xl:pt-14">
          <Card shown={shows(2)} className="bob">
            <p className="flex items-center gap-1.5 text-[0.6875rem] font-semibold tracking-[0.06em] text-[oklch(0.5_0.13_62)] uppercase dark:text-warning">
              <CircleAlertIcon className="size-3.5" aria-hidden="true" />
              Correction
              <span className="ml-auto inline-flex items-center gap-1 font-medium tracking-normal text-muted-foreground normal-case">
                <LockIcon className="size-3" aria-hidden="true" />
                Only you
              </span>
            </p>
            <p className="mt-2 text-sm leading-snug font-medium">
              pricing.pdf says{" "}
              <span className="text-[oklch(0.5_0.14_62)] dark:text-warning">₹1,200</span> per seat
              per month.
            </p>
            <span
              aria-hidden="true"
              className="absolute inset-y-3 left-0 w-[3px] rounded-r-full bg-warning"
            />
          </Card>
          <Card shown={shows(4)} className="bob-late">
            <p className="flex items-center gap-1.5 text-[0.6875rem] font-semibold tracking-[0.06em] text-brand-ink uppercase">
              <SparklesIcon className="size-3.5" aria-hidden="true" />
              CoCall · in the chat
            </p>
            <p className="mt-2 text-sm leading-snug text-foreground/85">
              Setup, two training sessions and a dedicated success manager.
            </p>
          </Card>
        </div>
      </div>

      <ul className="mt-12 grid grid-cols-2 gap-x-8 gap-y-5">
        {CAPABILITIES.map(({ icon: Icon, title, text }) => (
          <li key={title} className="flex gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-card/80 text-brand-ink shadow-[0_1px_2px_oklch(0.35_0.06_50/0.08)] ring-1 ring-border backdrop-blur">
              <Icon className="size-4" aria-hidden="true" />
            </span>
            <span className="min-w-0">
              <span className="block text-sm font-semibold tracking-[-0.01em]">{title}</span>
              <span className="block text-[0.8125rem] leading-snug text-muted-foreground">
                {text}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Window({ children }: { children: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-2xl border border-white/70 bg-card/80 shadow-[0_1px_2px_oklch(0.35_0.06_50/0.06),0_30px_70px_-30px_oklch(0.35_0.08_45/0.35)] backdrop-blur-xl dark:border-white/[0.08] dark:bg-card/75 dark:shadow-[0_30px_70px_-30px_oklch(0_0_0/0.8)]">
      <div className="flex items-center justify-between border-b px-5 py-3">
        <div className="flex items-center gap-2.5 text-sm font-semibold tracking-[-0.01em]">
          <span className="relative flex size-2">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-[oklch(0.65_0.2_25)] opacity-50" />
            <span className="relative inline-flex size-2 rounded-full bg-[oklch(0.62_0.21_25)]" />
          </span>
          Acme · pricing call
        </div>
        <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          <span className="flex h-3 items-center gap-[2px]" aria-hidden="true">
            {[0.5, 1, 0.65, 0.85].map((height, index) => (
              <span
                key={index}
                style={{ height: `${height * 100}%`, animationDelay: `${index * 140}ms` }}
                className="w-[2px] rounded-full bg-brand motion-safe:animate-wave"
              />
            ))}
          </span>
          Transcript
        </span>
      </div>
      {children}
    </div>
  );
}

function Line({
  shown,
  speaker,
  language,
  text,
  flagged = false,
}: {
  shown: boolean;
  speaker: string;
  language: string;
  text: string;
  flagged?: boolean;
}) {
  const invocation = text.startsWith("@CoCall");
  return (
    <li
      className={cn(
        "grid grid-cols-[2rem_1fr] gap-x-3 transition-all duration-700 ease-out",
        shown ? "translate-y-0 opacity-100" : "translate-y-2 opacity-0",
        "motion-reduce:translate-y-0 motion-reduce:opacity-100",
      )}
    >
      <SpeakerAvatar name={speaker} />
      <div className="min-w-0 space-y-1">
        <div className="flex items-center gap-2">
          <span className="text-[0.8125rem] font-semibold">{speaker}</span>
          <Tag hue={languageHue(language === "Hinglish" ? "Hindi" : language)}>{language}</Tag>
        </div>
        <p className="text-[0.9375rem] leading-relaxed text-foreground/85">
          {invocation ? (
            <>
              <span className="rounded-md bg-brand-soft px-1 py-px font-semibold text-brand-ink">
                @CoCall
              </span>
              {text.slice("@CoCall".length)}
            </>
          ) : flagged ? (
            <span className="underline decoration-warning decoration-wavy decoration-[1.5px] underline-offset-4 transition-colors">
              {text}
            </span>
          ) : (
            text
          )}
        </p>
      </div>
    </li>
  );
}

function Card({
  shown,
  className,
  children,
}: {
  shown: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    // The outer element bobs; the inner one fades in, so the two transforms don't collide.
    <div className={className}>
      <div
        className={cn(
          "relative overflow-hidden rounded-xl border border-white/70 bg-card/90 px-4 py-3.5 shadow-[0_1px_2px_oklch(0.35_0.06_50/0.06),0_18px_40px_-18px_oklch(0.35_0.08_45/0.4)] backdrop-blur-xl transition-all duration-700 ease-out dark:border-white/[0.08] dark:bg-card/85 dark:shadow-[0_18px_40px_-18px_oklch(0_0_0/0.8)]",
          shown ? "translate-y-0 scale-100 opacity-100" : "translate-y-2 scale-[0.97] opacity-0",
          "motion-reduce:translate-y-0 motion-reduce:scale-100 motion-reduce:opacity-100",
        )}
      >
        {children}
      </div>
    </div>
  );
}
