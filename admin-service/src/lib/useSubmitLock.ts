import { useCallback, useRef, useState } from "react";

/** Refuses a second submit while the first is still running; a ref, so a double click inside one render is caught too. */
export const useSubmitLock = () => {
  const running = useRef(false);
  const [busy, setBusy] = useState(false);
  const begin = useCallback(() => {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    return true;
  }, []);
  const end = useCallback(() => {
    running.current = false;
    setBusy(false);
  }, []);
  return { busy, begin, end };
};
