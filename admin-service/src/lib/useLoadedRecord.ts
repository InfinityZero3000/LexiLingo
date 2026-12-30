import { useCallback, useRef, useState } from "react";

type State<T> = { id: string | null; record: T | null; status: "idle" | "loading" | "ready" | "failed"; error: unknown };

const IDLE = { id: null, record: null, status: "idle", error: null } as const;

/**
 * Load a record, then edit it. `record` is always the one `id` names: it is empty while
 * loading and after a failure, and an answer for a record that is no longer selected is dropped.
 * An editor offers Save only for `record`.
 */
export const useLoadedRecord = <T>(load: (id: string) => Promise<T>, onLoaded?: (record: T) => void) => {
  const [state, setState] = useState<State<T>>(IDLE);
  // Which record is selected, and which selection it is: both readable after an await.
  const current = useRef<{ id: string | null }>({ id: null });
  const callbacks = useRef({ load, onLoaded });
  callbacks.current = { load, onLoaded };

  const open = useCallback(async (id: string) => {
    const mine = { id };
    current.current = mine;
    setState({ id, record: null, status: "loading", error: null });
    try {
      const record = await callbacks.current.load(id);
      if (current.current !== mine) return;
      callbacks.current.onLoaded?.(record);
      setState({ id, record, status: "ready", error: null });
    } catch (error) {
      if (current.current === mine) setState({ id, record: null, status: "failed", error });
    }
  }, []);

  /** Select a record that is already in hand, such as one just created. */
  const show = useCallback((id: string, record: T) => {
    current.current = { id };
    setState({ id, record, status: "ready", error: null });
  }, []);

  const close = useCallback(() => {
    current.current = { id: null };
    setState(IDLE);
  }, []);

  /** Change the loaded record; does nothing once another one is selected. */
  const update = useCallback((id: string, change: (record: T) => T) => {
    setState((prev) => (prev.id === id && prev.record !== null ? { ...prev, record: change(prev.record) } : prev));
  }, []);

  /** Taken before a request, answers after it whether the same selection is still on screen. */
  const selection = useCallback(() => {
    const mine = current.current;
    return () => current.current === mine;
  }, []);

  return { ...state, open, show, close, update, selection };
};
