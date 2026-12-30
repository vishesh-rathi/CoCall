import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useStored } from "@/hooks/useStored";

it("uses the last preference if only writes fail, then persists again when storage recovers", () => {
  const key = "test.quota";
  localStorage.setItem(key, "on");
  const { result } = renderHook(() => useStored(key));
  const write = vi.spyOn(Storage.prototype, "setItem").mockImplementationOnce(() => {
    throw new DOMException("Quota exceeded", "QuotaExceededError");
  });
  act(() => result.current[1]("off"));
  expect(result.current[0]).toBe("off");
  expect(localStorage.getItem(key)).toBe("on");
  act(() => result.current[1]("recovered"));
  expect(result.current[0]).toBe("recovered");
  expect(localStorage.getItem(key)).toBe("recovered");
  write.mockRestore();
  localStorage.removeItem(key);
});
