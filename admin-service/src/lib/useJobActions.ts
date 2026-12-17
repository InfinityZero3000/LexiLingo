import { useEffect, useRef, useState } from "react";

const POLL_MS = 2500;

export function useJobActions<Job>(
  id: string,
  active: boolean,
  fetchJob: (id: string, signal: AbortSignal) => Promise<Job>,
  onUpdated: (job: Job) => void,
) {
  const poll = useRef<AbortController | null>(null);
  const busy = useRef(false);
  const [action, setAction] = useState<{ pending: boolean; error?: string }>({ pending: false });

  useEffect(() => {
    if (!active || action.pending) return;
    const controller = new AbortController();
    const { signal } = controller;
    poll.current = controller;
    let timer = setTimeout(tick, POLL_MS);

    async function tick() {
      if (signal.aborted) return;
      try {
        const updated = await fetchJob(id, signal);
        if (!signal.aborted) onUpdated(updated);
      } catch {
        // Transient errors are retried on the next tick.
      }
      if (!signal.aborted) timer = setTimeout(tick, POLL_MS);
    }

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [id, active, fetchJob, onUpdated, action]);

  async function runAction(mutate: () => Promise<Job>, failure: string) {
    if (busy.current) return;
    busy.current = true;
    // Invalidate synchronously, even if React batches the start and finish.
    poll.current?.abort();
    setAction({ pending: true });
    try {
      onUpdated(await mutate());
      setAction({ pending: false });
    } catch (err) {
      setAction({ pending: false, error: err instanceof Error ? err.message : failure });
    } finally {
      busy.current = false;
    }
  }

  return { runAction, pending: action.pending, actionError: action.error };
}
