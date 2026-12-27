// @vitest-environment jsdom
// A send cannot be recalled, so nothing may leave before the admin has seen the audience and agreed.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../../lib/i18n";
import { ConfirmProvider } from "../ConfirmDialog";
import { NotificationCampaignDrawer } from "./NotificationCampaignDrawer";
import type { NotificationCampaignJob } from "../../lib/notificationCampaignApi";

const api = vi.hoisted(() => ({ applyNotificationCampaignJob: vi.fn() }));
vi.mock("../../lib/notificationCampaignApi", async (orig) => ({ ...(await orig<object>()), ...api }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const job = {
  id: "job-12345678", job_type: "targeted_push", status: "preview_ready", progress: { stage: "", percent: 100 },
  config: {}, artifact: { audience_size: 420, fcm_eligible: 300 }, warnings: [], blocking_errors: [], delivery_stats: {},
} as unknown as NotificationCampaignJob;

const mount = () =>
  render(
    <I18nProvider>
      <ConfirmProvider>
        <NotificationCampaignDrawer job={job} onClose={vi.fn()} onJobUpdated={vi.fn()} />
      </ConfirmProvider>
    </I18nProvider>,
  );

describe("sending a campaign", () => {
  it("asks first, naming the audience, and sends nothing when refused", async () => {
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Send Campaign" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("420");
    expect(dialog.textContent).toContain("300");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.applyNotificationCampaignJob).not.toHaveBeenCalled();
  });

  it("sends once after the admin agrees and stays disabled while pending", async () => {
    api.applyNotificationCampaignJob.mockReturnValue(new Promise(() => {}));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Send Campaign" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Send campaign" }));
    await waitFor(() => expect(api.applyNotificationCampaignJob).toHaveBeenCalledWith(job.id));
    expect((screen.getByRole("button", { name: "Sending…" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
