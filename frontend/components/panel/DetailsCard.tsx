import { ArrowUpRightIcon } from "lucide-react";
import type { ReactNode } from "react";

import { PlatformLogo } from "@/components/common/PlatformMark";
import { languageHue, Tag } from "@/components/common/Tag";
import { SideCard } from "@/components/panel/SideCard";
import type { Meeting, Utterance } from "@/lib/api";
import { formatDuration, languagesHeard, PLATFORM_LABELS } from "@/lib/meeting";

/** The meeting's facts: platform, link, duration, languages heard and who can see it. */
export function DetailsCard({
  meeting,
  utterances,
}: {
  meeting: Meeting;
  utterances: Utterance[];
}) {
  const languages = languagesHeard(utterances);
  const rows: [string, ReactNode][] = [
    [
      "Platform",
      <span key="platform" className="inline-flex items-center gap-2">
        <PlatformLogo platform={meeting.platform} className="size-[1.125rem] shrink-0" />
        {PLATFORM_LABELS[meeting.platform]}
      </span>,
    ],
    [
      "Link",
      <a
        key="link"
        href={meeting.url}
        target="_blank"
        rel="noreferrer"
        className="group/link inline-flex max-w-full items-center gap-1 text-foreground underline-offset-4 hover:underline"
      >
        <span className="truncate">{meeting.url.replace(/^https?:\/\//, "")}</span>
        <ArrowUpRightIcon
          className="size-3.5 shrink-0 text-muted-foreground transition-transform group-hover/link:translate-x-px group-hover/link:-translate-y-px"
          aria-hidden="true"
        />
      </a>,
    ],
  ];
  if (meeting.started_at) {
    rows.push([
      "Duration",
      meeting.ended_at ? formatDuration(meeting.started_at, meeting.ended_at) : "In progress",
    ]);
  }
  if (languages.length > 0) {
    rows.push([
      "Languages",
      <span key="languages" className="flex flex-wrap gap-1">
        {languages.map((language) => (
          <Tag key={language} hue={languageHue(language)}>
            {language}
          </Tag>
        ))}
      </span>,
    ]);
  }
  rows.push(["Your access", meeting.role === "owner" ? "Owner" : "Delegate"]);
  rows.push([
    "Shared with",
    meeting.delegates.length === 0 ? (
      <span className="text-muted-foreground">Only you</span>
    ) : (
      meeting.delegates.join(", ")
    ),
  ]);

  return (
    <SideCard title="Details" id="details-heading">
      <dl className="space-y-3.5 text-[0.9375rem]">
        {rows.map(([label, value]) => (
          <div key={label} className="grid grid-cols-[6rem_minmax(0,1fr)] items-center gap-3">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </div>
        ))}
      </dl>
    </SideCard>
  );
}
