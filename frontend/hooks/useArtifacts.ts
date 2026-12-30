"use client";

import { useMemo, useState } from "react";

import { useFeed } from "@/hooks/useMeetingFeed";
import { useTrashableList } from "@/hooks/useTrashableList";
import {
  type ArtifactRequest,
  createArtifact,
  deleteArtifact,
  listArtifacts,
  listArtifactTrash,
  restoreArtifact,
  reviseArtifact,
} from "@/lib/api";
import { withLive } from "@/lib/artifacts";
import type { ReportRead } from "@/lib/reading";

const ARTIFACTS = {
  name: "artifact",
  list: listArtifacts,
  listTrash: listArtifactTrash,
  remove: deleteArtifact,
  restore: restoreArtifact,
};

/**
 * The meeting's Artifacts, with each status change pushed live, and its Trash. Listed again as
 * the feed says they, or what they draw on, may have changed.
 */
export function useArtifacts(meetingId: string, report: ReportRead) {
  const live = useFeed((feed) => feed.artifacts);
  const changes = useFeed((feed) => feed.changes.artifacts);
  /** Moved to the Trash or purged here: a copy pushed before that mustn't bring it back. */
  const [trashedHere, setTrashedHere] = useState<ReadonlySet<string>>(new Set());
  const { items, change, trash, remove, restore, purge } = useTrashableList(
    meetingId,
    ARTIFACTS,
    changes,
    report,
    (id, gone) =>
      setTrashedHere((current) => {
        const next = new Set(current);
        if (gone) next.add(id);
        else next.delete(id);
        return next;
      }),
  );

  const artifacts = useMemo(
    () => (items === null ? null : withLive(items, live, trashedHere)),
    [items, live, trashedHere],
  );

  async function create(request: ArtifactRequest) {
    const created = await createArtifact(meetingId, request);
    change((current) => [created, ...current.filter((a) => a.id !== created.id)]);
  }

  async function revise(artifactId: string, instruction: string) {
    const revised = await reviseArtifact(meetingId, artifactId, instruction);
    change((current) => current.map((a) => (a.id === revised.id ? revised : a)));
  }

  return { artifacts, trash, create, revise, remove, restore, purge };
}
