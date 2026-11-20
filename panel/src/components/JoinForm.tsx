"use client";

import { type FormEvent, useState } from "react";

import { joinMeeting } from "@/lib/api";

// A failed join is still a Meeting (recorded as failed), so the list refreshes either way.
export function JoinForm({ onAttempted }: { onAttempted: () => Promise<void> }) {
  const [url, setUrl] = useState("");
  const [joining, setJoining] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setJoining(true);
    setError(null);
    try {
      await joinMeeting(url.trim());
      setUrl("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setJoining(false);
    }
    await onAttempted();
  }

  return (
    <form className="join" onSubmit={handleSubmit}>
      <label htmlFor="meeting-link">Meeting link</label>
      <div className="join-row">
        <input
          id="meeting-link"
          type="url"
          required
          placeholder="https://meet.google.com/abc-defg-hij"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
        />
        <button type="submit" disabled={joining}>
          {joining ? "Joining…" : "Join"}
        </button>
      </div>
      <p className="hint">
        Google Meet, Zoom or Teams. CoCall will post a notice in the meeting chat that it is
        transcribing for you.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </form>
  );
}
