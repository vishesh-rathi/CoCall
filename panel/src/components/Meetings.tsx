"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { JoinForm } from "@/components/JoinForm";
import { MeetingList } from "@/components/MeetingList";
import { getMe, listMeetings, type Meeting, SignedOutError, signOut, type User } from "@/lib/api";

const REFRESH_INTERVAL_MS = 5000;

export function Meetings() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [meetings, setMeetings] = useState<Meeting[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const handleError = useCallback(
    (error: unknown) => {
      if (error instanceof SignedOutError) router.replace("/sign-in");
      else setLoadError(error instanceof Error ? error.message : String(error));
    },
    [router],
  );

  const refresh = useCallback(async () => {
    try {
      setMeetings(await listMeetings());
      setLoadError(null);
    } catch (error) {
      handleError(error);
    }
  }, [handleError]);

  useEffect(() => {
    getMe().then(setUser, handleError);
    // Status changes come from the backend, so re-read the list while the page is open.
    const initial = setTimeout(refresh, 0);
    const timer = setInterval(refresh, REFRESH_INTERVAL_MS);
    return () => {
      clearTimeout(initial);
      clearInterval(timer);
    };
  }, [refresh, handleError]);

  async function handleSignOut() {
    await signOut();
    router.replace("/sign-in");
  }

  return (
    <main className="page">
      <header className="header">
        <h1>CoCall</h1>
        {user && (
          <div className="account">
            <span>{user.name}</span>
            <button type="button" className="link" onClick={handleSignOut}>
              Sign out
            </button>
          </div>
        )}
      </header>
      <JoinForm onAttempted={refresh} />
      {loadError && (
        <p role="alert" className="error">
          {loadError}
        </p>
      )}
      <MeetingList meetings={meetings} />
    </main>
  );
}
