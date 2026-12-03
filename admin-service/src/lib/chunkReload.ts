const KEY = "lexi_admin_chunk_reload_at";
const WINDOW_MS = 30_000;

const CHUNK_ERROR = /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Unable to preload CSS/i;

export const isChunkLoadError = (error: unknown): boolean => {
  const message = error instanceof Error ? error.message : typeof error === "string" ? error : "";
  return CHUNK_ERROR.test(message);
};

/** Reloads at most once per WINDOW_MS so a chunk that stays missing cannot loop. */
export const reloadOnceForStaleChunk = (now: number = Date.now()): boolean => {
  try {
    const last = Number(window.sessionStorage.getItem(KEY) ?? 0);
    if (last && now - last < WINDOW_MS) return false;
    window.sessionStorage.setItem(KEY, String(now));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
};

export const installChunkReloadGuard = (): void => {
  window.addEventListener("vite:preloadError", (event) => {
    if (reloadOnceForStaleChunk()) event.preventDefault();
  });
};
