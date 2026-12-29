// @vitest-environment jsdom
// Deactivating an admin revokes their sessions, so one click must not do it.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { AdminManagementPage } from "./AdminManagementPage";

const api = vi.hoisted(() => ({ apiFetch: vi.fn() }));
vi.mock("../lib/api", () => api);

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const admin = { id: "a1", email: "ops@example.com", display_name: "Ops", role_slug: "admin", is_active: true, created_at: "2026-01-01" };
const puts = () => api.apiFetch.mock.calls.filter(([, init]) => init?.method === "PUT");

const mount = async (put: () => Promise<unknown>) => {
  api.apiFetch.mockImplementation((url: string, init?: RequestInit) =>
    init?.method === "PUT" ? put() : Promise.resolve({ data: { users: url.includes("role=1") ? [admin] : [] } }),
  );
  render(<I18nProvider><ConfirmProvider><AdminManagementPage /></ConfirmProvider></I18nProvider>);
  return (await screen.findByRole("button", { name: "Deactivate" })) as HTMLButtonElement;
};

describe("deactivating an admin", () => {
  it("asks first and changes nothing when refused", async () => {
    fireEvent.click(await mount(() => Promise.resolve({})));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("ops@example.com");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(puts()).toHaveLength(0);
  });

  it("disables the action while pending and shows a refusal", async () => {
    let fail!: (error: Error) => void;
    const button = await mount(() => new Promise((_, reject) => (fail = reject)));
    fireEvent.click(button);
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(button.disabled).toBe(true));
    expect(puts()).toHaveLength(1);
    fail(new Error("Cannot deactivate the last admin"));
    expect((await screen.findByRole("alert")).textContent).toContain("last admin");
    expect((screen.getByRole("button", { name: "Deactivate" }) as HTMLButtonElement).disabled).toBe(false);
  });
});
