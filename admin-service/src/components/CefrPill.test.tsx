// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { CefrPill } from "./CefrPill";

afterEach(cleanup);

it("uses the same CEFR family for lowercase and padded level codes", () => {
  render(<CefrPill level=" b2 " />);
  expect(screen.getByText("b2").classList.contains("cefr-b")).toBe(true);
});

it("uses the neutral pill for missing or unrecognized levels", () => {
  const { rerender } = render(<CefrPill level={null} fallback="Unknown level" />);
  expect(screen.getByText("Unknown level").classList.contains("neutral")).toBe(true);
  rerender(<CefrPill level="B3" />);
  expect(screen.getByText("B3").classList.contains("neutral")).toBe(true);
});
