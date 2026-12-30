import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { useMeeting } from "@/hooks/useMeeting";
import { fakeBackend } from "@/test/fake-backend";
import { ID, MEETING, PATH } from "@/test/meeting-page";

afterEach(() => vi.useRealTimers());

it("keeps the same meeting across polls until a field of it changes", async () => {
  vi.useFakeTimers();
  let body = { ...MEETING, status: "in_call" };
  fakeBackend({ [`GET ${PATH}`]: () => ({ status: 200, body }) });
  const report = vi.fn();
  const refused = vi.fn();
  const { result } = renderHook(() => useMeeting(ID, report, refused));
  await act(() => vi.advanceTimersByTimeAsync(0));
  const first = result.current.meeting;
  expect(first).not.toBeNull();

  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(result.current.meeting).toBe(first);

  body = { ...body, hearing: false };
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(result.current.meeting?.hearing).toBe(false);
});
