/** Whether two parsed payloads say exactly the same: one schema gives them one key order. */
export const sameJson = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
