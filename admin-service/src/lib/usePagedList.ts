import { useEffect, useRef, useState } from "react";

export const PAGE_SIZE = 100;

/** Offset paging for list endpoints that send no total: one extra row says whether a next page exists. */
export function usePagedList<T>(
  fetchPage: (page: { limit: number; offset: number }) => Promise<{ data?: T[] | null }>,
  filterKey: string,
  onError: (error: unknown) => void,
) {
  const [position, setPosition] = useState({ filterKey, page: 1 });
  const [version, setVersion] = useState(0);
  const [rows, setRows] = useState<T[]>([]);
  const [hasNext, setHasNext] = useState(false);
  const [loading, setLoading] = useState(true);
  // New filters start at the first page, decided during render so no request goes out for the old page.
  if (position.filterKey !== filterKey) setPosition({ filterKey, page: 1 });
  const page = position.filterKey === filterKey ? position.page : 1;
  const latest = useRef({ fetchPage, onError });
  latest.current = { fetchPage, onError };

  useEffect(() => {
    let stale = false;
    setLoading(true);
    latest.current
      .fetchPage({ limit: PAGE_SIZE + 1, offset: (page - 1) * PAGE_SIZE })
      .then((res) => {
        if (stale) return;
        const found = res.data ?? [];
        // The last row of the last page was deleted: step back instead of showing an empty page.
        if (found.length === 0 && page > 1) {
          setPosition({ filterKey, page: page - 1 });
          return;
        }
        setRows(found.slice(0, PAGE_SIZE));
        setHasNext(found.length > PAGE_SIZE);
        setLoading(false);
      })
      .catch((error) => {
        if (stale) return;
        setLoading(false);
        latest.current.onError(error);
      });
    return () => {
      stale = true;
    };
  }, [filterKey, page, version]);

  return {
    rows,
    loading,
    page,
    hasNext,
    setPage: (next: number) => setPosition({ filterKey, page: next }),
    reload: () => setVersion((v) => v + 1),
  };
}
