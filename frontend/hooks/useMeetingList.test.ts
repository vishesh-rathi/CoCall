import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { useMeetingList } from "@/hooks/useMeetingList";

it("keeps a local deletion when a slow reconnect snapshot arrives, then accepts a later restore", async () => {
  const delayed = Promise.withResolvers<string[]>();
  const list = vi
    .fn()
    .mockResolvedValueOnce(["draft"])
    .mockReturnValueOnce(delayed.promise)
    // The deletion overtook the snapshot in flight, so the list is read again.
    .mockResolvedValueOnce([])
    .mockResolvedValueOnce(["restored"]);
  const report = vi.fn();
  const { result, rerender } = renderHook(
    (revision: number) => useMeetingList<string>("meeting", "list", list, revision, report),
    { initialProps: 0 },
  );
  await waitFor(() => expect(result.current.items).toEqual(["draft"]));
  rerender(1);
  act(() => result.current.change(() => []));
  await act(async () => delayed.resolve(["draft"]));
  expect(result.current.items).toEqual([]);
  rerender(2);
  await waitFor(() => expect(result.current.items).toEqual(["restored"]));
});

it("reads again after an edit overtakes a read in flight, so nothing that read held is lost", async () => {
  const delayed = Promise.withResolvers<string[]>();
  const list = vi
    .fn()
    .mockResolvedValueOnce(["a"])
    .mockReturnValueOnce(delayed.promise)
    .mockResolvedValue(["a2", "b"]);
  const report = vi.fn();
  const { result, rerender } = renderHook(
    (revision: number) => useMeetingList<string>("meeting", "list", list, revision, report),
    { initialProps: 0 },
  );
  await waitFor(() => expect(result.current.items).toEqual(["a"]));
  rerender(1);
  act(() => result.current.change(() => ["a2"]));
  await waitFor(() => expect(result.current.items).toEqual(["a2", "b"]));
});
