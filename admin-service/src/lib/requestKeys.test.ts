import { expect, it } from "vitest";
import { requestDone, requestKeyFor } from "./requestKeys";

it("keeps a key for retries of the same request and renews it once done", () => {
  const first = requestKeyFor("gift:u1", { amount: 5 });
  expect(requestKeyFor("gift:u1", { amount: 5 })).toBe(first);
  expect(requestKeyFor("gift:u1", { amount: 6 })).not.toBe(first);
  expect(requestKeyFor("gift:u2", { amount: 5 })).not.toBe(first);

  requestDone("gift:u1", { amount: 5 });
  expect(requestKeyFor("gift:u1", { amount: 5 })).not.toBe(first);
});
