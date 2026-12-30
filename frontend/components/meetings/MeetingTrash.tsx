"use client";

import { useEffect, useState } from "react";

import { TrashList } from "@/components/common/TrashList";
import { deleteMeeting, listMeetingTrash, type Meeting, restoreMeeting } from "@/lib/api";
import { PLATFORM_LABELS } from "@/lib/meeting";
import { formatIstMinute } from "@/lib/time";

type Props = {
  /** Told after a restore, so the meetings list can show it again. */
  onRestored: () => void;
  onError: (error: unknown) => void;
  className?: string;
};

/** The signed-in Owner's meetings in the Trash; nothing while it's empty. */
export function MeetingTrash({ onRestored, onError, className }: Props) {
  const [trash, setTrash] = useState<Meeting[]>([]);

  useEffect(() => {
    listMeetingTrash().then(setTrash, onError);
  }, [onError]);

  async function attempt(id: string, change: () => Promise<unknown>) {
    try {
      await change();
      setTrash((current) => current.filter((meeting) => meeting.id !== id));
    } catch (failure) {
      onError(failure);
    }
  }

  return (
    <TrashList
      className={className}
      items={trash.map((meeting) => ({
        id: meeting.id,
        name: `${PLATFORM_LABELS[meeting.platform]} · ${formatIstMinute(meeting.created_at)}`,
        purgeAt: meeting.purge_at,
      }))}
      onRestore={(id) =>
        attempt(id, async () => {
          await restoreMeeting(id);
          onRestored();
        })
      }
      onPurge={(id) => attempt(id, () => deleteMeeting(id, true))}
    />
  );
}
