"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useState } from "react";

import {
  addDelegate,
  deleteMeeting,
  getMeeting,
  type Meeting,
  removeDelegate,
  SignedOutError,
} from "@/lib/api";

export function MeetingSettings({ meetingId }: { meetingId: string }) {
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

  async function run(action: () => Promise<Meeting>) {
    setError(null);
    try {
      setMeeting(await action());
    } catch (failure) {
      handleError(failure);
    }
  }

  async function handleDelete() {
    setError(null);
    try {
      await deleteMeeting(meetingId);
      router.replace("/");
    } catch (failure) {
      handleError(failure);
    }
  }

  const isOwner = meeting?.role === "owner";
  return (
    <main className="page">
      <header className="header">
        <h1>Meeting settings</h1>
        <Link href="/">All meetings</Link>
      </header>
      {meeting && <p className="meeting-url">{meeting.url}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {meeting && (
        <>
          <Delegates
            delegates={meeting.delegates}
            canChange={isOwner}
            onAdd={(email) => run(() => addDelegate(meetingId, email))}
            onRemove={(email) => run(() => removeDelegate(meetingId, email))}
          />
          {isOwner ? (
            <DeleteMeeting onConfirm={handleDelete} />
          ) : (
            <p className="muted">Only the Owner can change Delegates or delete this meeting.</p>
          )}
        </>
      )}
    </main>
  );
}

type DelegatesProps = {
  delegates: string[];
  canChange: boolean;
  onAdd: (email: string) => Promise<void>;
  onRemove: (email: string) => Promise<void>;
};

function Delegates({ delegates, canChange, onAdd, onRemove }: DelegatesProps) {
  const [email, setEmail] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await onAdd(email.trim());
    setEmail("");
  }

  return (
    <section>
      <h2 id="delegates-heading">Delegates</h2>
      <p className="hint">
        Delegates sign in with this email and get the same access as you: the live Transcript
        and its export.
      </p>
      {delegates.length === 0 ? (
        <p className="muted">No Delegates yet.</p>
      ) : (
        <ul className="meetings" aria-labelledby="delegates-heading">
          {delegates.map((delegate) => (
            <li key={delegate} className="meeting">
              <span>{delegate}</span>
              {canChange && (
                <button
                  type="button"
                  className="link"
                  aria-label={`Remove ${delegate}`}
                  onClick={() => onRemove(delegate)}
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canChange && (
        <form className="join" onSubmit={handleSubmit}>
          <label htmlFor="delegate-email">Delegate email</label>
          <div className="join-row">
            <input
              id="delegate-email"
              type="email"
              required
              placeholder="colleague@example.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
            <button type="submit">Add</button>
          </div>
        </form>
      )}
    </section>
  );
}

function DeleteMeeting({ onConfirm }: { onConfirm: () => Promise<void> }) {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);

  async function handleConfirm() {
    setDeleting(true);
    try {
      await onConfirm();
    } finally {
      setDeleting(false);
    }
  }

  return (
    <section>
      <h2>Delete meeting</h2>
      {confirming ? (
        <div>
          <p>
            This permanently deletes the meeting, its Transcript and everything stored for it.
            It can&apos;t be undone. If CoCall is still in the call, it leaves first.
          </p>
          <div className="join-row">
            <button
              type="button"
              className="danger"
              disabled={deleting}
              onClick={handleConfirm}
            >
              {deleting ? "Deleting…" : "Delete permanently"}
            </button>
            <button type="button" className="link" onClick={() => setConfirming(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button type="button" className="danger" onClick={() => setConfirming(true)}>
          Delete meeting
        </button>
      )}
    </section>
  );
}
