// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "../lib/i18n";
import { RankingAgentPage } from "./RankingAgentPage";
import { NotificationCampaignPage } from "./NotificationCampaignPage";

const apiFetch = vi.hoisted(() => vi.fn());
vi.mock("../lib/api", () => ({ apiFetch }));
vi.mock("../components/ConfirmDialog", () => ({ useConfirm: () => async () => true }));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  apiFetch.mockReset();
});

describe.each([
  { Page: RankingAgentPage, type: "league_reset", status: "calculating" },
  { Page: NotificationCampaignPage, type: "targeted_push", status: "generating" },
])("$type polling", ({ Page, type, status }) => {
  const job = {
    id: "job1", job_type: type, status, progress: { stage: status, percent: 10 },
    blocking_errors: [], warnings: [], config: {}, delivery_stats: {}, created_at: "2026-01-01T00:00:00Z",
  };

  const start = async () => {
    apiFetch.mockResolvedValueOnce({ data: [job] });
    let finish!: (value: unknown) => void;
    apiFetch.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    vi.useFakeTimers();
    await act(async () => { render(<I18nProvider><Page /></I18nProvider>); });
    await act(async () => { await vi.advanceTimersByTimeAsync(7500); });
    expect(apiFetch).toHaveBeenCalledTimes(2);
    return () => finish({ data: job });
  };

  it("waits for each poll and discards an active response arriving after cancellation", async () => {
    const finish = await start();
    apiFetch.mockResolvedValueOnce({ data: { ...job, status: "cancelled" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Cancel" })); });
    expect(apiFetch.mock.calls[1][1].signal.aborted).toBe(true);
    await act(async () => finish());
    await act(async () => { await vi.advanceTimersByTimeAsync(7500); });
    expect(apiFetch).toHaveBeenCalledTimes(3);
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    expect(screen.getAllByText("Cancelled", { selector: "span" })).toHaveLength(2);
  });

  it("resumes polling if cancellation fails", async () => {
    const finish = await start();
    apiFetch.mockRejectedValueOnce(new Error("cancel failed")).mockResolvedValueOnce({ data: job });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Cancel" })); });
    await act(async () => finish());
    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    expect(apiFetch).toHaveBeenCalledTimes(4);
    expect(screen.getByText("cancel failed")).toBeTruthy();
  });
});
