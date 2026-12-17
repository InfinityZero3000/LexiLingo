// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";
import { RefreshButton } from "./RefreshButton";
import { I18nProvider } from "../lib/i18n";

const Probe = ({ fetcher }: { fetcher: () => Promise<number> }) => {
  const q = useQuery({ queryKey: ["probe"], queryFn: fetcher, staleTime: Infinity });
  return <span>{q.data ?? "…"}</span>;
};

const wrap = (ui: React.ReactNode, client = new QueryClient()) =>
  render(
    <QueryClientProvider client={client}>
      <I18nProvider>{ui}</I18nProvider>
    </QueryClientProvider>,
  );

afterEach(cleanup);

describe("RefreshButton", () => {
  it("refetches the active queries in place, without remounting", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(1).mockResolvedValueOnce(2);
    const onRemount = vi.fn();
    wrap(
      <>
        <Probe fetcher={fetcher} />
        <RefreshButton onRemount={onRemount} />
      </>,
    );
    await screen.findByText("1");

    fireEvent.click(screen.getByRole("button"));

    await screen.findByText("2");
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(onRemount).not.toHaveBeenCalled();
  });

  it("re-mounts the page when nothing on it uses react-query", async () => {
    const onRemount = vi.fn();
    wrap(<RefreshButton onRemount={onRemount} />);

    fireEvent.click(screen.getByRole("button"));

    await waitFor(() => expect(onRemount).toHaveBeenCalledTimes(1));
  });
});
