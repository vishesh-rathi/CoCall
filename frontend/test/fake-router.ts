import { beforeEach, vi } from "vitest";

/** The router every component gets; its calls are forgotten before each test. */
export const router = { replace: vi.fn(), push: vi.fn() };

beforeEach(() => {
  router.replace.mockReset();
  router.push.mockReset();
});

/** Stands in for next/navigation; installed for every test in vitest.setup.ts. */
export const fakeNavigationModule = {
  useRouter: () => router,
  useSearchParams: () => new URLSearchParams(),
};
