"use client";

import { useEffect } from "react";

import { useTrashableList } from "@/hooks/useTrashableList";
import type { ReportRead } from "@/lib/reading";
import {
  deleteMaterial,
  listMaterials,
  listMaterialTrash,
  restoreMaterial,
  setMaterialSharing,
  type Sharing,
  uploadMaterial,
} from "@/lib/api";

/** How often the Materials are re-read while any is Indexing. */
export const INDEXING_POLL_MS = 3000;

const MATERIALS = {
  name: "material",
  list: listMaterials,
  listTrash: listMaterialTrash,
  remove: deleteMaterial,
  restore: restoreMaterial,
};

/** The meeting's Materials, re-read while any is Indexing, and its Trash. */
export function useMaterials(
  meetingId: string,
  report: ReportRead,
  onSourcesChanged?: () => void,
  materialChanges = 0,
) {
  const {
    items: materials,
    change,
    refresh,
    ...rest
  } = useTrashableList(meetingId, MATERIALS, materialChanges, report, onSourcesChanged);
  const indexing =
    materials?.some(
      (material) =>
        material.state === "indexing" || (material.state === "ready" && !material.screened),
    ) ?? false;
  useEffect(() => {
    if (!indexing) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      await refresh();
      if (!stopped) timer = setTimeout(poll, INDEXING_POLL_MS);
    }
    timer = setTimeout(poll, INDEXING_POLL_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [indexing, refresh, materialChanges]);

  async function upload(file: File) {
    const added = await uploadMaterial(meetingId, file);
    change((current) => [...current.filter((m) => m.id !== added.id), added]);
  }

  async function share(materialId: string, sharing: Sharing) {
    const shared = await setMaterialSharing(meetingId, materialId, sharing);
    change((current) => current.map((m) => (m.id === shared.id ? shared : m)));
  }

  return { materials, upload, share, ...rest };
}
