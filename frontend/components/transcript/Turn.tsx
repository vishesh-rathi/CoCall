"use client";

import { type CSSProperties, memo, type ReactNode } from "react";

import { BrandMark } from "@/components/shell/Brand";
import { CopyButton } from "@/components/common/CopyButton";
import { SpeakerAvatar, speakerHue } from "@/components/common/SpeakerAvatar";
import { languageHue, Tag } from "@/components/common/Tag";
import { ConflictNote, CorrectionNote, SupportedMark } from "@/components/verdicts/VerdictNotes";
import type { Script, Utterance, Verdict } from "@/lib/api";
import { languagesHeard, TIME_ZONE_LABEL } from "@/lib/meeting";
import { formatIst, formatIstTime } from "@/lib/time";
import { utteranceAnchor } from "@/lib/transcript";
import { cn } from "@/lib/utils";
import { useClickToCopy } from "@/hooks/useClickToCopy";

/** The brand's orange, so the Agent's turns are tinted like its mark wherever a hue is used. */
const AGENT_HUE = 43;
/** One array, so a line without Verdicts isn't drawn again each time another arrives. */
const NO_VERDICTS: Verdict[] = [];

type TurnProps = {
  meetingId: string;
  utterances: Utterance[];
  verdicts: Map<number, Verdict[]>;
  script: Script;
};

/**
 * Whether a turn would be drawn the same. Each new line regroups every turn and each new Verdict
 * makes a new map, so what they hold is compared: only the turn that changed is drawn again.
 */
function sameTurn(before: TurnProps, after: TurnProps): boolean {
  return (
    before.meetingId === after.meetingId &&
    before.script === after.script &&
    sameItems(before.utterances, after.utterances) &&
    after.utterances.every(({ id }) =>
      sameItems(before.verdicts.get(id) ?? NO_VERDICTS, after.verdicts.get(id) ?? NO_VERDICTS),
    )
  );
}

const sameItems = <T,>(a: T[], b: T[]) =>
  a === b || (a.length === b.length && a.every((item, index) => item === b[index]));

/**
 * One speaker's run of Utterances: their avatar, then their name and the languages they spoke
 * heading the lines, each line with its time beside it. The Agent's spoken answers carry the
 * brand mark and an "Agent" tag on a soft brand tint that spans the whole turn, so its lines
 * stay aligned with everyone else's.
 */
export const Turn = memo(function Turn({ meetingId, utterances, verdicts, script }: TurnProps) {
  const first = utterances[0]!;
  const agent = first.by_agent;
  const languages = languagesHeard(utterances);
  return (
    <section
      role="group"
      aria-label={agent ? `Said by ${first.speaker}, the Agent` : `Said by ${first.speaker}`}
      style={{ "--hue": agent ? AGENT_HUE : speakerHue(first.speaker) } as CSSProperties}
      className={cn(
        "grid grid-cols-1 py-3 sm:grid-cols-[2rem_minmax(0,1fr)] sm:gap-x-3.5",
        agent &&
          "-mx-2 my-1 rounded-xl bg-[oklch(0.978_0.014_65)] px-2 ring-1 ring-[oklch(0.91_0.035_60/0.7)] ring-inset sm:-mx-3 sm:px-3 dark:bg-[oklch(0.25_0.025_var(--hue)/0.55)] dark:ring-[oklch(0.55_0.06_var(--hue)/0.2)]",
      )}
    >
      <div className="hidden pt-1 sm:block" aria-hidden="true">
        {agent ? (
          <BrandMark className="size-8" />
        ) : (
          <SpeakerAvatar name={first.speaker} className="size-8 text-[0.6875rem]" />
        )}
      </div>
      <ol className="min-w-0">
        {utterances.map((utterance, index) => (
          <UtteranceRow
            key={utterance.id}
            meetingId={meetingId}
            utterance={utterance}
            verdicts={verdicts.get(utterance.id) ?? NO_VERDICTS}
            script={script}
            header={
              index === 0 ? (
                <div className="flex min-h-8 flex-wrap items-center gap-x-2 gap-y-1">
                  {agent ? (
                    <BrandMark className="size-6 sm:hidden" />
                  ) : (
                    <SpeakerAvatar name={first.speaker} size="sm" className="size-6 sm:hidden" />
                  )}
                  <span className="truncate text-[0.9375rem] font-semibold tracking-[-0.01em] text-foreground">
                    {first.speaker}
                  </span>
                  {agent && (
                    <Tag hue={AGENT_HUE} className="h-5 px-1.5 text-[0.6875rem]">
                      Agent
                    </Tag>
                  )}
                  {languages.map((language) => (
                    <Tag
                      key={language}
                      hue={languageHue(language)}
                      className="h-5 px-1.5 text-[0.6875rem]"
                    >
                      {language}
                    </Tag>
                  ))}
                </div>
              ) : null
            }
          />
        ))}
      </ol>
    </section>
  );
}, sameTurn);

const UtteranceRow = memo(function UtteranceRow({
  meetingId,
  utterance,
  verdicts,
  script,
  header,
}: {
  meetingId: string;
  utterance: Utterance;
  verdicts: Verdict[];
  script: Script;
  header: ReactNode;
}) {
  const native = script === "native";
  const text = native ? utterance.text : utterance.code_mixed_text;
  const corrections = verdicts.filter((verdict) => verdict.outcome === "contradicted");
  const conflicts = verdicts.filter((verdict) => verdict.outcome === "conflicting");
  // A line may hold a Claim borne out and another corrected: each shows.
  const supported = verdicts.filter((verdict) => verdict.outcome === "supported");
  const clipboard = useClickToCopy(text);
  return (
    // Focusable so a jump from a Correction lands here; outlined only while that jump marks it.
    <li
      id={utteranceAnchor(utterance.id)}
      tabIndex={-1}
      className="scroll-mt-32 rounded-lg transition-shadow duration-300 outline-none data-[located]:ring-2 data-[located]:ring-warning/50"
    >
      {header}
      <div className="group relative -mx-2 grid grid-cols-1 items-start gap-x-3 rounded-lg px-2 py-0.5 transition-colors duration-150 hover:bg-foreground/[0.035] sm:grid-cols-[5.5rem_minmax(0,1fr)_1.75rem] dark:hover:bg-foreground/[0.05]">
        <Timestamp iso={utterance.started_at} />
        <div className="min-w-0">
          <p className="reading max-w-[72ch] text-foreground">
            <span
              data-testid="utterance-text"
              lang={native ? (utterance.language ?? undefined) : undefined}
              title="Click to copy"
              onClick={clipboard.onClick}
              className={cn(
                "-mx-0.5 cursor-copy rounded box-decoration-clone px-0.5 transition-colors duration-300",
                clipboard.copied && "bg-brand-soft/70",
              )}
            >
              {text}
            </span>
            {interrupted(utterance) && (
              <span className="ml-1.5 text-sm text-muted-foreground">(interrupted)</span>
            )}
            {supported.length > 0 && <SupportedMark meetingId={meetingId} verdicts={supported} />}
          </p>
          {corrections.map((correction) => (
            <CorrectionNote key={correction.id} meetingId={meetingId} verdict={correction} />
          ))}
          {conflicts.map((conflict) => (
            <ConflictNote key={conflict.id} meetingId={meetingId} verdict={conflict} />
          ))}
        </div>
        <CopyButton
          label="Copy line"
          size="icon-sm"
          copied={clipboard.copied}
          onCopy={clipboard.copy}
          className="mt-0.5 hidden opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100 sm:inline-flex"
        />
      </div>
    </li>
  );
});

/** The Agent stores what it said as far as it was heard, ending in "—" when it was cut off. */
function interrupted(utterance: Utterance): boolean {
  return utterance.by_agent && utterance.text.endsWith("\u2014");
}

/** When the line was said: the IST time alone, quiet beside the words; the day is the divider
 * above, and the full date and time are in its tooltip. */
function Timestamp({ iso }: { iso: string }) {
  return (
    <time
      dateTime={iso}
      title={`${formatIst(iso)} ${TIME_ZONE_LABEL}`}
      className="tabular text-[0.75rem] leading-7 font-medium whitespace-nowrap text-muted-foreground/90 transition-colors group-hover:text-foreground/70 sm:leading-[1.75rem]"
    >
      {formatIstTime(iso)}
    </time>
  );
}
