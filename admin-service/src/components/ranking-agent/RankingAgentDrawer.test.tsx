// @vitest-environment jsdom
// Grants cannot be taken back from this screen, so they wait for an explicit yes.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../../lib/i18n";
import { ConfirmProvider } from "../ConfirmDialog";
import { RankingAgentDrawer } from "./RankingAgentDrawer";
import type { RankingAgentJob } from "../../lib/rankingAgentApi";

const api = vi.hoisted(() => ({ applyRankingAgentJob: vi.fn() }));
vi.mock("../../lib/rankingAgentApi", async (orig) => ({ ...(await orig<object>()), ...api }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const job = {
  id: "job-12345678", job_type: "achievement_batch", status: "preview_ready", progress: { stage: "", percent: 100 },
  config: {}, artifact: { total_users_affected: 57, total_xp_to_award: 1140, achievements: [] },
  warnings: [], blocking_errors: [], created_entity_ids: {},
} as unknown as RankingAgentJob;

const mount = () =>
  render(
    <I18nProvider>
      <ConfirmProvider>
        <RankingAgentDrawer job={job} onClose={vi.fn()} onJobUpdated={vi.fn()} />
      </ConfirmProvider>
    </I18nProvider>,
  );

describe("applying a ranking job", () => {
  it("asks first, naming the learners, and applies only after a yes", async () => {
    api.applyRankingAgentJob.mockReturnValue(new Promise(() => {}));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Apply to live DB" }));
    let dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("57 learners");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.applyRankingAgentJob).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Apply to live DB" }));
    dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Apply to live DB" }));
    await waitFor(() => expect(api.applyRankingAgentJob).toHaveBeenCalledWith(job.id));
    expect((screen.getByRole("button", { name: "Applying…" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
