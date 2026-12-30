"use client";

import { ArrowDownIcon } from "lucide-react";
import { memo, useMemo } from "react";

import { LiveBadge, ReconnectingBadge } from "@/components/common/StatusBadge";
import { ScriptSwitch } from "@/components/transcript/ScriptSwitch";
import {
  DayDivider,
  ListeningTail,
  LoadingTurns,
  TranscriptEmpty,
} from "@/components/transcript/TranscriptStates";
import { Turn } from "@/components/transcript/Turn";
import { Button } from "@/components/ui/button";
import type { MeetingStatus, Script, Utterance, Verdict } from "@/lib/api";
import { isActive } from "@/lib/meeting";
import { formatIstDay, sameIstDay } from "@/lib/time";
import { groupTurns, verdictsByUtterance } from "@/lib/transcript";
import { cn } from "@/lib/utils";
import { useFollowLatest } from "@/hooks/useFollowLatest";

type Props = {
  meetingId: string;
  utterances: Utterance[];
  /** Shown only here, never to the meeting (ADR 0003). */
  verdicts: Verdict[];
  loaded: boolean;
  status: MeetingStatus | null;
  /** Whether the live connection is down, so lines show late. */
  reconnecting?: boolean;
  /** Whether the call's audio reaches CoCall. */
  hearing?: boolean;
  script: Script;
  onScriptChange: (script: Script) => void;
  className?: string;
};

/** Drawn again only for a change of its own: the page around it re-renders every few seconds. */
export const LiveTranscript = memo(function LiveTranscript({
  meetingId,
  utterances,
  verdicts,
  loaded,
  status,
  reconnecting = false,
  hearing = true,
  script,
  onScriptChange,
  className,
}: Props) {
  const live = status !== null && isActive(status);
  const listening = status === "in_call" && hearing && !reconnecting;
  const { end, behind, jumpToLatest } = useFollowLatest(utterances.length, live);
  return (
    <section
      aria-label="Transcript"
      className={cn("surface relative flex min-h-0 min-w-0 flex-col rounded-2xl", className)}
    >
      <TranscriptHeader
        reconnecting={live && reconnecting}
        listening={listening}
        script={script}
        onScriptChange={onScriptChange}
      />
      {/* Scrolls on its own once the card is held to the window's height; otherwise the page does. */}
      <div className="scrollbar-slim flex min-h-0 flex-auto flex-col overflow-y-auto overscroll-contain">
        <TranscriptBody
          meetingId={meetingId}
          utterances={utterances}
          verdicts={verdicts}
          loaded={loaded}
          status={status}
          hearing={hearing}
          listening={listening}
          script={script}
        />
        <div ref={end} />
      </div>
      {live && behind && utterances.length > 0 && (
        // Sticky, not fixed: a transform on any ancestor would tie a fixed one to that ancestor.
        // On phones it sits above the floating Ask button, which shares the bottom of the window.
        <div className="pointer-events-none sticky bottom-18 z-20 -mt-12 flex h-12 shrink-0 items-start justify-center sm:bottom-3">
          <Button
            onClick={jumpToLatest}
            className="pointer-events-auto h-9 animate-rise rounded-full px-4 shadow-[0_8px_24px_-6px_oklch(0.35_0.06_50/35%)]"
          >
            <ArrowDownIcon data-icon="inline-start" />
            Jump to latest
          </Button>
        </div>
      )}
    </section>
  );
});

type HeaderProps = Pick<Props, "script" | "onScriptChange"> & {
  reconnecting: boolean;
  listening: boolean;
};

function TranscriptHeader({ reconnecting, listening, script, onScriptChange }: HeaderProps) {
  return (
    <div className="sticky top-14 z-10 flex min-h-14 flex-wrap items-center justify-between gap-x-3 gap-y-2 rounded-t-2xl border-b bg-card/85 px-4 py-2.5 backdrop-blur-xl sm:px-6">
      <div className="flex min-w-0 items-center gap-2.5">
        <h2 className="font-display text-base font-semibold tracking-[-0.015em]">Transcript</h2>
        {reconnecting && <ReconnectingBadge />}
        {listening && <LiveBadge />}
      </div>
      <ScriptSwitch value={script} onChange={onScriptChange} />
    </div>
  );
}

type BodyProps = Pick<Props, "meetingId" | "utterances" | "verdicts" | "loaded" | "status"> &
  Pick<Props, "script"> & { hearing: boolean; listening: boolean };

/** The lines as turns under their days, or what stands in while there are none. */
function TranscriptBody({
  meetingId,
  utterances,
  verdicts,
  loaded,
  status,
  hearing,
  listening,
  script,
}: BodyProps) {
  const judged = useMemo(() => verdictsByUtterance(verdicts), [verdicts]);
  const turns = useMemo(() => groupTurns(utterances), [utterances]);

  if (utterances.length === 0) {
    return loaded ? <TranscriptEmpty status={status} hearing={hearing} /> : <LoadingTurns />;
  }
  return (
    <div className="px-3 pt-1 pb-6 sm:px-6 sm:pb-8">
      {turns.map((turn, index) => {
        const at = turn[0]!.started_at;
        const previous = turns[index - 1]?.[0]!.started_at;
        const newDay = previous === undefined || !sameIstDay(previous, at);
        return (
          <div key={turn[0]!.id}>
            {newDay && <DayDivider day={formatIstDay(at)} />}
            <Turn meetingId={meetingId} utterances={turn} verdicts={judged} script={script} />
          </div>
        );
      })}
      {listening && <ListeningTail />}
    </div>
  );
}
