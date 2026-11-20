"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ExportControl } from "@/components/ExportControl";
import { LiveTranscript } from "@/components/LiveTranscript";
import { getMeeting, type Meeting, SignedOutError } from "@/lib/api";

type Props = { meetingId: string; reconnectDelayMs?: number };

export function MeetingDetail({ meetingId, reconnectDelayMs }: Props) {
  const router = useRouter();
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleError = useCallback(
    (failure: unknown) => {
      if (failure instanceof SignedOutError) router.replace("/sign-in");
      else setError(failure instanceof Error ? failure.message : String(failure));
    },
    [router],
  );

  useEffect(() => {
    getMeeting(meetingId).then(setMeeting, handleError);
  }, [meetingId, handleError]);

  return (
    <main className="page">
      <header className="header">
        <h1>Transcript</h1>
        <Link href="/">All meetings</Link>
      </header>
      {meeting && (
        <div className="meeting-summary">
          <span className="meeting-url">{meeting.url}</span>
          <div className="meeting-actions">
            <ExportControl meetingId={meeting.id} onError={handleError} />
            <Link href={`/meetings/${meeting.id}/settings`}>Settings</Link>
          </div>
        </div>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <LiveTranscript
        meetingId={meetingId}
        onError={handleError}
        reconnectDelayMs={reconnectDelayMs}
      />
    </main>
  );
}
