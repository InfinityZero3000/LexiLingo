// @vitest-environment jsdom
import { renderHook, act } from "@testing-library/react";
import { expect, it } from "vitest";
import { useSubmitLock } from "./useSubmitLock";

it("lets only the first of two quick submits through until it ends", () => {
  const { result } = renderHook(() => useSubmitLock());
  let first = false, second = false;
  act(() => { first = result.current.begin(); second = result.current.begin(); });
  expect([first, second]).toEqual([true, false]);
  expect(result.current.busy).toBe(true);
  act(() => result.current.end());
  expect(result.current.busy).toBe(false);
  act(() => { first = result.current.begin(); });
  expect(first).toBe(true);
});
