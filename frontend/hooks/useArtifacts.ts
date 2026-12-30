"use client";

import { useMemo, useState } from "react";

import { useTrashableList } from "@/hooks/useTrashableList";
import {
  type Artifact,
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
 * The meeting's Artifacts, with each status change pushed `live`, and its Trash. Listed again
 * after a source change or live socket subscription, so nothing pushed while it was down is missed.
 */
export function useArtifacts(
  meetingId: string,
  live: Record<string, Artifact>,
  sourceRevision: number,
  report: ReportRead,
) {
  /** Moved to the Trash or purged here: a copy pushed before that mustn't bring it back. */
  const [trashedHere, setTrashedHere] = useState<ReadonlySet<string>>(new Set());
  const { items, change, trash, remove, restore, purge } = useTrashableList(
    meetingId,
    ARTIFACTS,
    sourceRevision,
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
