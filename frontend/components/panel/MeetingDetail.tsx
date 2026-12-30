"use client";

import { Settings2Icon } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { AppShell } from "@/components/shell/AppShell";
import { BackLink } from "@/components/shell/BackLink";
import { type ArtifactsSummary, ArtifactsCard } from "@/components/artifacts/ArtifactsCard";
import { ASK_COMPOSER_ID, AskDock, DOCKED_INSET } from "@/components/ask/AskDock";
import { CorrectionsCard } from "@/components/verdicts/CorrectionsCard";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { DetailsCard } from "@/components/panel/DetailsCard";
import { ExportMenu } from "@/components/panel/ExportMenu";
import { HearingNotice } from "@/components/panel/HearingNotice";
import { HeaderSkeleton, MeetingHeader } from "@/components/panel/MeetingHeader";
import { TalkTimeCard } from "@/components/panel/TalkTimeCard";
import { LiveTranscript } from "@/components/transcript/LiveTranscript";
import { MeetingMaterials } from "@/components/materials/MeetingMaterials";
import { MeetingsRail } from "@/components/meetings/MeetingsRail";
import { ChatAnswersCard } from "@/components/panel/ChatAnswersCard";
import { SidePanel, TabCount } from "@/components/panel/SidePanel";
import { VoiceCard } from "@/components/panel/VoiceCard";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Script } from "@/lib/api";
import { isActive } from "@/lib/meeting";
import { shownCorrections } from "@/lib/transcript";
import { cn } from "@/lib/utils";
import { useAskPanel } from "@/hooks/useAskPanel";
import { useCorrectionAlerts } from "@/hooks/useCorrectionAlerts";
import { useLiveTranscript } from "@/hooks/useLiveTranscript";
import { useMediaQuery } from "@/hooks/useMediaQuery";
import { useMeeting } from "@/hooks/useMeeting";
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
  const { utterances, verdicts, voice, ...live } = useLiveTranscript(
    meetingId,
    active,
    report,
    onRefused,
  );
  const [script, setScript] = useState<Script>("native");
  const [tab, setTab] = useState("overview");
  const [artifactsSummary, setArtifactsSummary] = useState<ArtifactsSummary>(NO_ARTIFACTS);
  const [materialProblem, setMaterialProblem] = useState(false);
  const askPanel = useAskPanel(ASK_COMPOSER_ID);
  // The page makes room for Ask only where it docks; elsewhere it's a sheet over the page.
  const docked = meeting !== null && askPanel.open && askPanel.docks;
  // Beside the page, the list of every meeting, where it still leaves the Transcript room.
  const railShown = useMediaQuery(docked ? RAIL_WHEN_DOCKED : RAIL_WHEN_UNDOCKED);
  const fit = docked ? FIT_WHEN_DOCKED : FIT_WHEN_UNDOCKED;
  const corrections = useMemo(() => shownCorrections(verdicts, utterances), [verdicts, utterances]);
  const alerts = useCorrectionAlerts({
    meetingId,
    corrections,
    utterances,
    ready: live.loaded && live.verdictsLoaded,
    onShow: askPanel.uncoverPage,
  });

  return (
    <AppShell
      headerClassName={docked ? DOCKED_INSET : undefined}
      fullBleed={railShown}
      className={fit.page}
    >
      <div
        className={cn(
          "flex flex-1 transition-[padding] duration-200 ease-out",
          fit.body,
          docked && DOCKED_INSET,
        )}
      >
        {railShown && <MeetingsRail currentId={meetingId} className="flex" />}
        <main
          className={cn(
            "mx-auto w-full max-w-[90rem] min-w-0 flex-1 px-4 pt-5 pb-24 min-[1920px]:max-w-[110rem] min-[1920px]:px-10 sm:px-6 sm:pt-7 lg:px-8",
            fit.main,
          )}
        >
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
                <Button variant="outline" size="sm" className="bg-card" onClick={retry}>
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
          <div
            className={cn(
              "grid items-start gap-5 sm:gap-6 2xl:gap-8",
              docked ? DOCKED_GRID : UNDOCKED_GRID,
              fit.grid,
            )}
          >
            {/* Each column is as tall as what it holds, up to the height the page leaves it. */}
            <div className={cn("min-w-0 animate-rise [animation-delay:60ms]", fit.column)}>
              <LiveTranscript
                className={fit.card}
                meetingId={meetingId}
                utterances={utterances}
                verdicts={verdicts}
                loaded={live.loaded}
                status={meeting?.status ?? null}
                reconnecting={live.reconnecting}
                hearing={meeting?.hearing}
                script={script}
                onScriptChange={setScript}
              />
            </div>
            {meeting && (
              <SidePanel
                tabs={[
                  {
                    id: "overview",
                    label: "Overview",
                    content: (
                      <>
                        {meeting.voice && voice !== null && active && (
                          <VoiceCard
                            meetingId={meeting.id}
                            state={voice}
                            onChange={live.setVoice}
                            revision={live.voiceRevision}
                          />
                        )}
                        {active && (
                          <ChatAnswersCard
                            revision={live.chatRevision}
                            meetingId={meeting.id}
                            report={report}
                          />
                        )}
                        <DetailsCard meeting={meeting} utterances={utterances} />
                        <TalkTimeCard
                          meetingId={meeting.id}
                          utterances={utterances}
                          ownersSide={meeting.owners_side}
                          onChanged={onChanged}
                        />
                      </>
                    ),
                  },
                  {
                    id: "artifacts",
                    label: "Artifacts",
                    badge: artifactsSummary.writing ? (
                      <Spinner className="size-3 text-muted-foreground" aria-label="Writing" />
                    ) : (
                      artifactsSummary.count > 0 && (
                        <TabCount label={`${artifactsSummary.count} Artifacts`}>
                          {artifactsSummary.count}
                        </TabCount>
                      )
                    ),
                    content: (
                      <ArtifactsCard
                        meetingId={meeting.id}
                        live={live.artifacts}
                        sourceRevision={live.artifactRevision}
                        report={report}
                        onSummary={setArtifactsSummary}
                      />
                    ),
                  },
                  {
                    id: "materials",
                    label: "Materials",
                    badge: materialProblem && (
                      <TabCount tone="attention" label="A Material failed">
                        !
                      </TabCount>
                    ),
                    content: (
                      <MeetingMaterials
                        meetingId={meeting.id}
                        report={report}
                        onProblem={setMaterialProblem}
                        onSourcesChanged={live.onSourcesChanged}
                        materialChanges={live.sourceRevision}
                      />
                    ),
                  },
                  {
                    id: "corrections",
                    label: "Corrections",
                    badge:
                      alerts.unread.size > 0 ? (
                        <TabCount tone="attention" label={`${alerts.unread.size} new`}>
                          {alerts.unread.size}
                        </TabCount>
                      ) : undefined,
                    content: (
                      <CorrectionsCard
                        corrections={corrections}
                        utterances={utterances}
                        unread={alerts.unread}
                        onOpen={alerts.open}
                        onMarkAllRead={alerts.markAllRead}
                        desktopAlerts={alerts.desktop.state}
                        onToggleDesktopAlerts={() => void alerts.desktop.toggle()}
                      />
                    ),
                  },
                ]}
                value={tab}
                onValueChange={setTab}
                className={cn("animate-rise [animation-delay:120ms]", fit.side)}
              />
            )}
          </div>
        </main>
      </div>
      {meeting && (
        <AskDock
          meetingId={meeting.id}
          materialChanges={live.sourceRevision}
          open={askPanel.open}
          docks={askPanel.docks}
          onOpen={askPanel.show}
          onClose={askPanel.hide}
        />
      )}
    </AppShell>
  );
}

const RAIL_WHEN_UNDOCKED = "(min-width: 1280px)";
const RAIL_WHEN_DOCKED = "(min-width: 1800px)";

const NO_ARTIFACTS: ArtifactsSummary = { count: 0, writing: false };

// Literal class lists, so Tailwind finds every one of them. With Ask docked there's less width,
// so the side panel joins the Transcript one breakpoint later and sits under it until then. On
// large monitors the page and the panel widen a step.
const UNDOCKED_GRID =
  "lg:grid-cols-[minmax(0,1fr)_21rem] xl:grid-cols-[minmax(0,1fr)_23rem] min-[1920px]:grid-cols-[minmax(0,1fr)_26rem]";
const DOCKED_GRID =
  "xl:grid-cols-[minmax(0,1fr)_21rem] 2xl:grid-cols-[minmax(0,1fr)_23rem] min-[1920px]:grid-cols-[minmax(0,1fr)_25rem]";
// Side by side, the page is held to the window and never scrolls as a whole: each column is as
// tall as what it holds until it reaches the window's bottom, then scrolls inside. Stacked, on
// narrower screens, the page scrolls as usual. Undocked, the side panel stops short of the floating
// Ask button at the window's bottom right, so the button never covers it.
const FIT_WHEN_UNDOCKED = {
  page: "lg:h-dvh lg:overflow-hidden",
  body: "lg:min-h-0",
  main: "lg:flex lg:min-h-0 lg:flex-col lg:pb-6",
  grid: "lg:min-h-0 lg:flex-1 lg:grid-rows-[minmax(0,1fr)]",
  column: "lg:flex lg:max-h-full lg:min-h-0 lg:flex-col",
  card: "lg:max-h-full",
  side: "lg:max-h-[calc(100%-3.75rem)]",
};
const FIT_WHEN_DOCKED = {
  page: "xl:h-dvh xl:overflow-hidden",
  body: "xl:min-h-0",
  main: "xl:flex xl:min-h-0 xl:flex-col xl:pb-6",
  grid: "xl:min-h-0 xl:flex-1 xl:grid-rows-[minmax(0,1fr)]",
  column: "xl:flex xl:max-h-full xl:min-h-0 xl:flex-col",
  card: "xl:max-h-full",
  side: "xl:max-h-full",
};
