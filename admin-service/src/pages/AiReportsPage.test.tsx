// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../lib/i18n";
import { AiReportsPage } from "./AiReportsPage";

const api = vi.hoisted(() => ({ listAiReports: vi.fn(), setAiReportStatus: vi.fn() }));
const perms = vi.hoisted(() => ({ update: true }));
vi.mock("../lib/aiReportsApi", async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock("../lib/usePermissions", () => ({ usePermissions: () => ({ can: () => perms.update }) }));

const report = (over = {}) => ({
  id: "r1", source: "lexi_chat", question: "Is it 'an hour'?", answer: "No, say 'a hour'.", reason: "wrong",
  note: "it is an hour", status: "open", created_at: "2026-12-28T00:00:00Z", reviewed_at: null, ...over,
});

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider><AiReportsPage /></I18nProvider>
    </QueryClientProvider>,
  );

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  perms.update = true;
  api.listAiReports.mockReset().mockResolvedValue({ items: [report()], total: 1, open: 1 });
  api.setAiReportStatus.mockReset().mockResolvedValue(report({ status: "resolved" }));
});
afterEach(cleanup);

describe("AiReportsPage", () => {
  it("opens on the open reports and closes one", async () => {
    mount();
    expect(await screen.findByText("No, say 'a hour'.")).toBeTruthy();
    expect(api.listAiReports).toHaveBeenCalledWith({ status: "open", reason: "", limit: 20, offset: 0 });
    api.listAiReports.mockResolvedValue({ items: [], total: 0, open: 0 });
    fireEvent.click(screen.getByRole("button", { name: "Mark as fixed" }));
    await waitFor(() => expect(api.setAiReportStatus).toHaveBeenCalledWith("r1", "resolved"));
    expect(await screen.findByText("No reports here")).toBeTruthy();
  });

  it("asks the server again for each filter", async () => {
    mount();
    await screen.findByTestId("report-r1");
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "confusing" } });
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "all" } });
    await waitFor(() =>
      expect(api.listAiReports).toHaveBeenLastCalledWith({ status: "all", reason: "confusing", limit: 20, offset: 0 }),
    );
  });

  it("shows no actions to someone who may only read, and says when a change failed", async () => {
    perms.update = false;
    mount();
    await screen.findByTestId("report-r1");
    expect(screen.queryByRole("button", { name: "Mark as fixed" })).toBeNull();
    cleanup();
    perms.update = true;
    api.setAiReportStatus.mockRejectedValue(new Error("x"));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByTestId("report-r1")).toBeTruthy();
  });
});
