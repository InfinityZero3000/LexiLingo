// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { I18nProvider } from "../../lib/i18n";
import { NotificationCampaignModal } from "./NotificationCampaignModal";

const api = vi.hoisted(() => ({ createNotificationCampaignJob: vi.fn() }));
vi.mock("../../lib/notificationCampaignApi", async (orig) => ({ ...(await orig<object>()), ...api }));

afterEach(() => {
  cleanup();
  api.createNotificationCampaignJob.mockReset();
});

const fill = (container: HTMLElement) => {
  const [title] = container.querySelectorAll<HTMLInputElement>("input.input-field");
  fireEvent.change(title, { target: { value: "Hello" } });
  fireEvent.change(container.querySelector("textarea")!, { target: { value: "World" } });
};

const submit = (container: HTMLElement) => fireEvent.submit(container.querySelector("form")!);

describe("NotificationCampaignModal audience", () => {
  it("requires an FCM token for a push", async () => {
    api.createNotificationCampaignJob.mockResolvedValue({ id: "j" });
    const { container } = render(<I18nProvider><NotificationCampaignModal onClose={vi.fn()} onJobCreated={vi.fn()} /></I18nProvider>);
    fill(container);
    submit(container);
    await waitFor(() => expect(api.createNotificationCampaignJob).toHaveBeenCalled());
    expect(api.createNotificationCampaignJob.mock.calls[0][0].config.audience.filters.has_fcm_token).toBe(true);
  });

  it("does not require one for an in-app broadcast", async () => {
    api.createNotificationCampaignJob.mockResolvedValue({ id: "j" });
    const { container } = render(<I18nProvider><NotificationCampaignModal onClose={vi.fn()} onJobCreated={vi.fn()} /></I18nProvider>);
    fireEvent.click(screen.getByRole("button", { name: /In-App Broadcast/ }));
    fill(container);
    submit(container);
    await waitFor(() => expect(api.createNotificationCampaignJob).toHaveBeenCalled());
    const payload = api.createNotificationCampaignJob.mock.calls[0][0];
    expect(payload.job_type).toBe("in_app_broadcast");
    expect(payload.config.audience.filters.has_fcm_token).toBe(false);
  });

  it("refuses a scheduled push without a send time", async () => {
    const { container } = render(<I18nProvider><NotificationCampaignModal onClose={vi.fn()} onJobCreated={vi.fn()} /></I18nProvider>);
    fireEvent.click(screen.getByRole("button", { name: /Scheduled Push/ }));
    fill(container);
    submit(container);
    expect(await screen.findByText("Choose a send time for a scheduled notification.")).toBeTruthy();
    expect(api.createNotificationCampaignJob).not.toHaveBeenCalled();
  });

  it("does not call the send time UTC, since it is entered in local time", () => {
    render(<I18nProvider><NotificationCampaignModal onClose={vi.fn()} onJobCreated={vi.fn()} /></I18nProvider>);
    fireEvent.click(screen.getByRole("button", { name: /Scheduled Push/ }));
    expect(screen.queryByText(/UTC/)).toBeNull();
  });
});
