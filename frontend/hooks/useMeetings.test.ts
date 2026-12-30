import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";

import { useMeetings } from "@/hooks/useMeetings";
import { fakeBackend } from "@/test/fake-backend";
import { MEETING } from "@/test/meeting-page";

it("lets an older read that answers last change nothing", async () => {
  const slow = Promise.withResolvers<{ status: number; body: unknown }>();
  let reads = 0;
  fakeBackend({
    "GET /api/meetings": () => (++reads === 1 ? slow.promise : { status: 200, body: [MEETING] }),
  });
  const { result } = renderHook(() => useMeetings(60_000));
  await waitFor(() => expect(reads).toBe(1));

  await act(() => result.current.refresh());
  await act(async () => slow.resolve({ status: 200, body: [] }));
  await act(() => new Promise((resolve) => setTimeout(resolve, 10)));

  expect(result.current.meetings).toHaveLength(1);
});
