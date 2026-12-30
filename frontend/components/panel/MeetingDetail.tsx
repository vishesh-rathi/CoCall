"use client";

import { Settings2Icon } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { AppShell } from "@/components/shell/AppShell";
import { BackLink } from "@/components/shell/BackLink";
import { ASK_COMPOSER_ID, AskDock } from "@/components/ask/AskDock";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { ExportMenu } from "@/components/panel/ExportMenu";
import { HearingNotice } from "@/components/panel/HearingNotice";
import { HeaderSkeleton, MeetingHeader } from "@/components/panel/MeetingHeader";
import { LiveTranscript } from "@/components/transcript/LiveTranscript";
import { MeetingsRail } from "@/components/meetings/MeetingsRail";
import { MeetingSidePanel } from "@/components/panel/MeetingSidePanel";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Meeting, Script } from "@/lib/api";
import { isActive } from "@/lib/meeting";
import { shownCorrections } from "@/lib/transcript";
import { cn } from "@/lib/utils";
import { useAskPanel } from "@/hooks/useAskPanel";
import { useCorrectionAlerts } from "@/hooks/useCorrectionAlerts";
import { useMeeting } from "@/hooks/useMeeting";
import { MeetingFeedContext, useFeedPart, useOpenMeetingFeed } from "@/hooks/useMeetingFeed";
import { useMeetingLayout } from "@/hooks/useMeetingLayout";
import { usePageReads } from "@/hooks/usePageReads";

type Props = { meetingId: string };

/**
 * The meeting's page. Every read it makes recovers by itself, so nothing typed on it is lost to a
 * failure; only losing access takes the page away.
 */
export function MeetingDetail({ meetingId }: Props) {
  const [refused, setRefused] = useState(false);
  if (refused)
    return (
      <AppShell>
        <main className="mx-auto max-w-lg px-4 py-8">
          <ErrorAlert>You can&apos;t see this meeting. Your access may have changed.</ErrorAlert>
          <Link href="/" className="mt-4 inline-block underline">
            All meetings
          </Link>
        </main>
      </AppShell>
    );
  return <MeetingPage key={meetingId} onRefused={setRefused} meetingId={meetingId} />;
}

function MeetingPage({ meetingId, onRefused }: Props & { onRefused: (value: true) => void }) {
  const { error, report, retry } = usePageReads();
  const { meeting, onChanged } = useMeeting(meetingId, report, onRefused);
  const active = meeting !== null && isActive(meeting.status);
  const feed = useOpenMeetingFeed(meetingId, active, report, onRefused);
  const utterances = useFeedPart(feed, (now) => now.utterances);
  const verdicts = useFeedPart(feed, (now) => now.verdicts);
  const loaded = useFeedPart(feed, (now) => now.loaded);
  const verdictsLoaded = useFeedPart(feed, (now) => now.verdictsLoaded);
  const reconnecting = useFeedPart(feed, (now) => now.reconnecting);
  const [script, setScript] = useState<Script>("native");
  const askPanel = useAskPanel(ASK_COMPOSER_ID);
  const { inset, railShown, fit } = useMeetingLayout(meeting !== null, askPanel);
  const corrections = useMemo(() => shownCorrections(verdicts, utterances), [verdicts, utterances]);
  const alerts = useCorrectionAlerts({
    meetingId,
    corrections,
    utterances,
    ready: loaded && verdictsLoaded,
    onShow: askPanel.uncoverPage,
  });

  return (
    <MeetingFeedContext value={feed}>
      <AppShell headerClassName={inset} fullBleed={railShown} className={fit.page}>
        <div
          className={cn("flex flex-1 transition-[padding] duration-200 ease-out", fit.body, inset)}
        >
          {railShown && <MeetingsRail currentId={meetingId} className="flex" />}
          <main
            className={cn(
              "mx-auto w-full max-w-[90rem] min-w-0 flex-1 px-4 pt-5 pb-24 min-[1920px]:max-w-[110rem] min-[1920px]:px-10 sm:px-6 sm:pt-7 lg:px-8",
              fit.main,
            )}
          >
            <MeetingTop
              meeting={meeting}
              script={script}
              error={error}
              onRetry={retry}
              railShown={railShown}
            />
            <div className={cn("grid items-start gap-5 sm:gap-6 2xl:gap-8", fit.columns, fit.grid)}>
              {/* Each column is as tall as what it holds, up to the height the page leaves it. */}
              <div className={cn("min-w-0 animate-rise [animation-delay:60ms]", fit.column)}>
                <LiveTranscript
                  className={fit.card}
                  meetingId={meetingId}
                  utterances={utterances}
                  verdicts={verdicts}
                  loaded={loaded}
                  status={meeting?.status ?? null}
                  reconnecting={reconnecting}
                  hearing={meeting?.hearing}
                  script={script}
                  onScriptChange={setScript}
                />
              </div>
              {meeting && (
                <MeetingSidePanel
                  meeting={meeting}
                  onChanged={onChanged}
                  corrections={corrections}
                  alerts={alerts}
                  report={report}
                  className={cn("animate-rise [animation-delay:120ms]", fit.side)}
                />
              )}
            </div>
          </main>
        </div>
        {meeting && (
          <AskDock
            meetingId={meeting.id}
            open={askPanel.open}
            docks={askPanel.docks}
            onOpen={askPanel.show}
            onClose={askPanel.hide}
          />
        )}
      </AppShell>
    </MeetingFeedContext>
  );
}

type TopProps = {
  meeting: Meeting | null;
  /** What the Export downloads the Transcript in. */
  script: Script;
  /** Why a read of the page is failing, if one is. */
  error: string | null;
  onRetry: () => void;
  railShown: boolean;
};

/** Above the columns: the way back, which meeting this is, and anything wrong with it. */
function MeetingTop({ meeting, script, error, onRetry, railShown }: TopProps) {
  return (
    <>
      {!railShown && <BackLink href="/">All meetings</BackLink>}
      <div className={cn("mb-6 shrink-0 animate-rise sm:mb-8", !railShown && "mt-4")}>
        {meeting ? (
          <MeetingHeader meeting={meeting}>
            <ExportMenu meetingId={meeting.id} script={script} />
            <Tooltip>
              <TooltipTrigger asChild>
                <Button asChild variant="outline" size="icon-lg" className="bg-card">
                  <Link href={`/meetings/${meeting.id}/settings`} aria-label="Settings">
                    <Settings2Icon />
                  </Link>
                </Button>
              </TooltipTrigger>
              <TooltipContent>Delegates and deletion</TooltipContent>
            </Tooltip>
          </MeetingHeader>
        ) : (
          !error && <HeaderSkeleton />
        )}
      </div>
      {error && (
        <ErrorAlert
          className="mb-6 shrink-0"
          action={
            <Button variant="outline" size="sm" className="bg-card" onClick={onRetry}>
              Try again
            </Button>
          }
        >
          {error}
        </ErrorAlert>
      )}
      {meeting?.status === "in_call" && !meeting.hearing && (
        <HearingNotice meeting={meeting} className="mb-6 shrink-0" />
      )}
    </>
  );
}
