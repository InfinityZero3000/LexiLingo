// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { installChunkReloadGuard, isChunkLoadError, reloadOnceForStaleChunk } from "./chunkReload";

const reload = vi.fn();

beforeEach(() => {
  reload.mockReset();
  window.sessionStorage.clear();
  Object.defineProperty(window, "location", { configurable: true, value: { ...window.location, reload } });
});

describe("isChunkLoadError", () => {
  it("matches the browser messages for a missing chunk", () => {
    expect(isChunkLoadError(new Error("Failed to fetch dynamically imported module: https://x/assets/A-1.js"))).toBe(true);
    expect(isChunkLoadError(new Error("error loading dynamically imported module"))).toBe(true);
    expect(isChunkLoadError(new Error("Importing a module script failed."))).toBe(true);
  });
  it("ignores ordinary errors", () => {
    expect(isChunkLoadError(new Error("Cannot read properties of undefined"))).toBe(false);
    expect(isChunkLoadError(null)).toBe(false);
  });
});

describe("reloadOnceForStaleChunk", () => {
  it("reloads the first time and refuses a second reload inside the window", () => {
    expect(reloadOnceForStaleChunk(1_000_000)).toBe(true);
    expect(reloadOnceForStaleChunk(1_005_000)).toBe(false);
    expect(reload).toHaveBeenCalledTimes(1);
  });
  it("allows another reload once the window has passed", () => {
    reloadOnceForStaleChunk(1_000_000);
    expect(reloadOnceForStaleChunk(1_100_000)).toBe(true);
    expect(reload).toHaveBeenCalledTimes(2);
  });
});

describe("installChunkReloadGuard", () => {
  it("reloads once on vite:preloadError and does not loop", () => {
    installChunkReloadGuard();
    const first = new Event("vite:preloadError", { cancelable: true });
    window.dispatchEvent(first);
    window.dispatchEvent(new Event("vite:preloadError", { cancelable: true }));
    expect(reload).toHaveBeenCalledTimes(1);
    expect(first.defaultPrevented).toBe(true);
  });
});
