"use client";

import { useMeetingList } from "@/hooks/useMeetingList";
import type { ReportRead } from "@/lib/reading";

type Resource<T> = {
  /** Names its reads to the page: a "material" reads "materials" and "material-trash". */
  name: string;
  list: (meetingId: string) => Promise<T[]>;
  listTrash: (meetingId: string) => Promise<T[]>;
  remove: (meetingId: string, id: string, permanently?: boolean) => Promise<void>;
  restore: (meetingId: string, id: string) => Promise<T>;
};

/**
 * What a meeting holds of one `resource`, null until listed, and its Trash. Both are listed again
 * at each `revision`, and how each load went goes to `report`; the changes throw, so the caller
 * can show why next to what was tried. `onMoved` hears of each move in or out of the list.
 */
export function useTrashableList<T extends { id: string }>(
  meetingId: string,
  resource: Resource<T>,
  revision: number,
  report: ReportRead,
  onMoved?: (id: string, gone: boolean) => void,
) {
  const { name, list, listTrash } = resource;
  const { items, change, refresh } = useMeetingList(meetingId, `${name}s`, list, revision, report);
  const trash = useMeetingList(meetingId, `${name}-trash`, listTrash, revision, report);

  const without = (id: string) => (current: T[]) => current.filter((item) => item.id !== id);

  /** Moves it to the Trash, which is re-read for when it will be purged. */
  async function remove(id: string) {
    await resource.remove(meetingId, id);
    onMoved?.(id, true);
    change(without(id));
    await trash.refresh();
  }

  async function restore(id: string) {
    const restored = await resource.restore(meetingId, id);
    trash.change(without(id));
    onMoved?.(id, false);
    change((current) => [...without(id)(current), restored]);
  }

  /** Purges it for good, from the Trash or straight from the list. */
  async function purge(id: string) {
    await resource.remove(meetingId, id, true);
    trash.change(without(id));
    onMoved?.(id, true);
    change(without(id));
  }

  return { items, change, refresh, trash: trash.items ?? [], remove, restore, purge };
}
