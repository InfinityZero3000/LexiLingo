// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { I18nProvider } from "../../lib/i18n";
import { ConfirmProvider } from "../ConfirmDialog";
import type { ContentAgentJob } from "../../lib/contentAgentApi";
import { ContentAgentDrawer } from "./ContentAgentDrawer";

const api = vi.hoisted(() => ({
  getContentAgentJob: vi.fn(),
  getContentAgentPreview: vi.fn(),
  retryContentAgentJob: vi.fn(),
  cancelContentAgentJob: vi.fn(),
}));
vi.mock("../../lib/contentAgentApi", async (orig) => ({ ...(await orig<object>()), ...api }));

const job = (over: Partial<ContentAgentJob> = {}): ContentAgentJob => ({
  id: "job-1", status: "failed", config: {}, progress: { percentage: 0 }, source_manifest: [],
  warnings: [], blocking_errors: [], created_entity_ids: {},
  created_at: "2026-06-15T00:00:00Z", updated_at: "2026-06-15T00:01:00Z", ...over,
});

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  Object.values(api).forEach((fn) => fn.mockReset());
});
afterEach(cleanup);

const mount = (onJobChange = vi.fn()) => {
  render(
    <I18nProvider>
      <ConfirmProvider>
        <ContentAgentDrawer jobId="job-1" initialJob={job()} onClose={vi.fn()} onApplied={vi.fn()} onJobChange={onJobChange} />
      </ConfirmProvider>
    </I18nProvider>,
  );
  return onJobChange;
};

describe("ContentAgentDrawer job sync", () => {
  it("tells the page about a retried job", async () => {
    api.retryContentAgentJob.mockResolvedValue(job({ status: "generating" }));
    const onJobChange = mount();
    fireEvent.click(await screen.findByRole("button", { name: /retry/i }));
    await waitFor(() => expect(onJobChange).toHaveBeenCalledWith(expect.objectContaining({ status: "generating" })));
  });

  it("tells the page about a manual refresh", async () => {
    api.getContentAgentJob.mockResolvedValue(job({ status: "cancelled" }));
    const onJobChange = mount();
    fireEvent.click(await screen.findByRole("button", { name: "Refresh job" }));
    await waitFor(() => expect(onJobChange).toHaveBeenCalledWith(expect.objectContaining({ status: "cancelled" })));
  });

  it("shows an error when a manual refresh fails instead of an unhandled rejection", async () => {
    api.getContentAgentJob.mockRejectedValue(new Error("network down"));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Refresh job" }));
    expect(await screen.findByText("network down")).toBeTruthy();
  });
});
