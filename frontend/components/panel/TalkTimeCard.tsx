"use client";

import { UsersRoundIcon } from "lucide-react";
import { type CSSProperties, useMemo, useState } from "react";

import { EmptyState } from "@/components/common/EmptyState";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { SpeakerAvatar, speakerHue } from "@/components/common/SpeakerAvatar";
import { SideCard } from "@/components/panel/SideCard";
import { Switch } from "@/components/ui/switch";
import { useApiErrors } from "@/hooks/useApiErrors";
import { type Meeting, setOnOwnersSide, type Utterance } from "@/lib/api";

type Speaker = { key: string; name: string; seconds: number; agent: boolean };

/** Each speaker with their seconds spoken, the longest first, and everyone's together. */
function talkTime(utterances: Utterance[]) {
  const speakers = new Map<string, Speaker>();
  for (const u of utterances) {
    const seconds = Math.max(0, (Date.parse(u.ended_at) - Date.parse(u.started_at)) / 1000);
    const key = u.by_agent ? "agent" : u.speaker_key;
    const known = speakers.get(key);
    // The name they show now: a participant may rename themselves mid-call.
    speakers.set(key, {
      key,
      name: u.speaker,
      seconds: (known?.seconds ?? 0) + seconds,
      agent: u.by_agent,
    });
  }
  const longestFirst = [...speakers.values()].sort((a, b) => b.seconds - a.seconds);
  return { speakers: longestFirst, total: longestFirst.reduce((sum, s) => sum + s.seconds, 0) };
}

/**
 * Who spoke, their share of the time spent speaking, and which of them speak for the Owner's
 * side: once anyone is marked, CoCall backs a figure it says in the call only with their lines,
 * so a client's "40% off" can't become CoCall's offer.
 */
export function TalkTimeCard({
  meetingId,
  utterances,
  ownersSide,
  onChanged,
}: {
  meetingId: string;
  utterances: Utterance[];
  ownersSide: string[];
  /** The meeting as marking a speaker left it. */
  onChanged: (meeting: Meeting) => void;
}) {
  const { error, attempt } = useApiErrors();
  const [sending, setSending] = useState<string | null>(null);

  async function mark(key: string, on: boolean) {
    setSending(key);
    await attempt(async () => onChanged(await setOnOwnersSide(meetingId, key, on)));
    setSending(null);
  }

  const { speakers, total } = useMemo(() => talkTime(utterances), [utterances]);
  const side = new Set(ownersSide);
  return (
    <SideCard
      title="Talk time"
      id="speakers-heading"
      aside={
        speakers.length > 0 && (
          <span className="tabular text-xs text-muted-foreground">
            {speakers.length} {speakers.length === 1 ? "speaker" : "speakers"}
          </span>
        )
      }
    >
      {speakers.length === 0 ? (
        <EmptyState icon={UsersRoundIcon} title="No one has spoken yet">
          Each speaker&apos;s share of the conversation shows here.
        </EmptyState>
      ) : (
        <div className="space-y-4">
          <ul className="space-y-3.5" aria-labelledby="speakers-heading">
            {speakers.map(({ key, name, seconds, agent }) => {
              const share = total > 0 ? Math.round((seconds / total) * 100) : 0;
              return (
                <li key={key} className="space-y-2">
                  <div className="flex items-center gap-2.5">
                    <SpeakerAvatar name={name} size="sm" />
                    <span className="min-w-0 flex-1 truncate text-[0.9375rem] font-medium">
                      {name}
                    </span>
                    {!agent && (
                      <label className="flex shrink-0 cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
                        Our side
                        <Switch
                          size="sm"
                          checked={side.has(key)}
                          disabled={sending !== null}
                          onCheckedChange={(on) => void mark(key, on)}
                          aria-label={`${name} speaks for our side`}
                        />
                      </label>
                    )}
                    <span className="tabular w-9 text-right text-sm font-semibold text-muted-foreground">
                      {share}%
                    </span>
                  </div>
                  <div
                    className="h-2 overflow-hidden rounded-full bg-muted"
                    role="meter"
                    aria-label={`${name}'s share of speaking time`}
                    aria-valuenow={share}
                    aria-valuemin={0}
                    aria-valuemax={100}
                  >
                    <div
                      style={{ "--hue": speakerHue(name), width: `${share}%` } as CSSProperties}
                      className="h-full rounded-full bg-[linear-gradient(90deg,oklch(0.72_0.14_var(--hue)),oklch(0.62_0.16_var(--hue)))] transition-[width] duration-700 ease-out"
                    />
                  </div>
                </li>
              );
            })}
          </ul>
          {error && <ErrorAlert>{error}</ErrorAlert>}
          <p className="text-xs leading-relaxed text-muted-foreground">
            {side.size > 0
              ? "CoCall repeats a price or discount in the call only if your side said it, or it's in a shared file or on the web."
              : "Mark who speaks for your side. Until you do, CoCall may repeat a price or discount anyone but the asker said."}
          </p>
        </div>
      )}
    </SideCard>
  );
}
