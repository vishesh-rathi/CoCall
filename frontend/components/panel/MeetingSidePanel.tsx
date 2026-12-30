"use client";

import { useState } from "react";

import { type ArtifactsSummary, ArtifactsCard } from "@/components/artifacts/ArtifactsCard";
import { MeetingMaterials } from "@/components/materials/MeetingMaterials";
import { ChatAnswersCard } from "@/components/panel/ChatAnswersCard";
import { DetailsCard } from "@/components/panel/DetailsCard";
import { SidePanel, TabCount } from "@/components/panel/SidePanel";
import { TalkTimeCard } from "@/components/panel/TalkTimeCard";
import { VoiceCard } from "@/components/panel/VoiceCard";
import { Spinner } from "@/components/ui/spinner";
import { CorrectionsCard } from "@/components/verdicts/CorrectionsCard";
import type { useCorrectionAlerts } from "@/hooks/useCorrectionAlerts";
import type { useLiveTranscript } from "@/hooks/useLiveTranscript";
import type { Meeting, Verdict } from "@/lib/api";
import { isActive } from "@/lib/meeting";
import type { ReportRead } from "@/lib/reading";

type OverviewProps = {
  meeting: Meeting;
  /** Takes the meeting as a change made here left it. */
  onChanged: (meeting: Meeting) => void;
  live: ReturnType<typeof useLiveTranscript>;
  report: ReportRead;
};

type Props = OverviewProps & {
  corrections: Verdict[];
  alerts: ReturnType<typeof useCorrectionAlerts>;
  className?: string;
};

const NO_ARTIFACTS: ArtifactsSummary = { count: 0, writing: false };

/** The tabs beside the Transcript, each badged with what's waiting in it. */
export function MeetingSidePanel({ corrections, alerts, className, ...overview }: Props) {
  const { meeting, live, report } = overview;
  const [tab, setTab] = useState("overview");
  const [artifactsSummary, setArtifactsSummary] = useState<ArtifactsSummary>(NO_ARTIFACTS);
  const [materialProblem, setMaterialProblem] = useState(false);

  return (
    <SidePanel
      tabs={[
        { id: "overview", label: "Overview", content: <Overview {...overview} /> },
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
              utterances={live.utterances}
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
      className={className}
    />
  );
}

/** The voice and chat while the meeting is on, then what's known about it. */
function Overview({ meeting, onChanged, live, report }: OverviewProps) {
  const active = isActive(meeting.status);
  return (
    <>
      {meeting.voice && live.voice !== null && active && (
        <VoiceCard
          meetingId={meeting.id}
          state={live.voice}
          onChange={live.setVoice}
          revision={live.voiceRevision}
        />
      )}
      {active && (
        <ChatAnswersCard revision={live.chatRevision} meetingId={meeting.id} report={report} />
      )}
      <DetailsCard meeting={meeting} utterances={live.utterances} />
      <TalkTimeCard
        meetingId={meeting.id}
        utterances={live.utterances}
        ownersSide={meeting.owners_side}
        onChanged={onChanged}
      />
    </>
  );
}
