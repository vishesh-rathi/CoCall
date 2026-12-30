"use client";

import { useUser } from "@clerk/nextjs";

import { AppShell } from "@/components/shell/AppShell";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { JoinForm } from "@/components/meetings/JoinForm";
import { MeetingList } from "@/components/meetings/MeetingList";
import { MeetingStats } from "@/components/meetings/MeetingStats";
import { MeetingTrash } from "@/components/meetings/MeetingTrash";
import { PageHeader } from "@/components/shell/PageHeader";
import { useApiErrors } from "@/hooks/useApiErrors";
import { useMeetings } from "@/hooks/useMeetings";

const REFRESH_INTERVAL_MS = 5000;

export function Meetings() {
  const { meetings, error, refresh } = useMeetings(REFRESH_INTERVAL_MS);
  // Its own, as each re-read of the list clears that list's error.
  const trash = useApiErrors();
  const { user } = useUser();

  return (
    <AppShell>
      <main className="stagger mx-auto w-full max-w-5xl flex-1 space-y-8 px-4 pt-8 pb-20 sm:space-y-10 sm:px-6 sm:pt-12">
        <PageHeader
          eyebrow={
            user?.firstName && (
              <p className="text-sm font-medium text-brand-ink">Welcome back, {user.firstName}</p>
            )
          }
          title="Meetings"
          description="CoCall sits in your calls with you: it keeps a live Transcript, answers when asked, and quietly checks what’s said against your Materials."
        />
        <JoinForm onAttempted={refresh} />
        {error && <ErrorAlert>{error}</ErrorAlert>}
        {meetings && meetings.length > 0 && <MeetingStats meetings={meetings} />}
        <MeetingList meetings={meetings} />
        {trash.error && <ErrorAlert>{trash.error}</ErrorAlert>}
        <MeetingTrash
          onRestored={() => {
            trash.setError(null);
            void refresh();
          }}
          onError={trash.handleError}
        />
      </main>
    </AppShell>
  );
}
