import Link from "next/link";

import type { Meeting } from "@/lib/api";

const PLATFORM_LABELS: Record<Meeting["platform"], string> = {
  google_meet: "Google Meet",
  zoom: "Zoom",
  teams: "Teams",
};

const STATUS_LABELS: Record<Meeting["status"], string> = {
  created: "Created",
  joining: "Joining",
  in_call: "In call",
  ended: "Ended",
  failed: "Couldn't join",
};

export function MeetingList({ meetings }: { meetings: Meeting[] | null }) {
  if (meetings === null) return <p className="muted">Loading meetings…</p>;
  if (meetings.length === 0) return <p className="muted">No meetings yet.</p>;
  return (
    <ul className="meetings">
      {meetings.map((meeting) => (
        <li key={meeting.id} className="meeting">
          <div>
            <Link className="meeting-url" href={`/meetings/${meeting.id}`}>
              {meeting.url}
            </Link>
            <div className="muted">
              <span>{PLATFORM_LABELS[meeting.platform]}</span> ·{" "}
              <time dateTime={meeting.created_at}>
                {new Date(meeting.created_at).toLocaleString()}
              </time>
            </div>
          </div>
          <div className="meeting-actions">
            <span className={`status status-${meeting.status}`}>
              {STATUS_LABELS[meeting.status]}
            </span>
            <Link href={`/meetings/${meeting.id}/settings`}>Settings</Link>
          </div>
        </li>
      ))}
    </ul>
  );
}
