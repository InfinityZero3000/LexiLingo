// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../../lib/i18n";
import { UserLevelExamPanel } from "./UserLevelExamPanel";

const api = vi.hoisted(() => ({ getUserLevelExam: vi.fn(), excuseLevelExamSitting: vi.fn(), EXCUSE_MIN_REASON: 20 }));
vi.mock("../../lib/userSupportApi", () => ({ ...api }));

const sitting = (over = {}) => ({
  id: "s1", status: "expired", engine: "fixed-sections-v1", from_level: "A1", result_level: null,
  levels: ["A2", "B1"], started_at: "2026-12-24T09:00:00Z", submitted_at: null, excusable: true, ...over,
});

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  api.getUserLevelExam.mockReset();
  api.excuseLevelExamSitting.mockReset();
});
afterEach(cleanup);

const mount = (canExcuse = true) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider><UserLevelExamPanel userId="u1" canExcuse={canExcuse} /></I18nProvider>
    </QueryClientProvider>,
  );

describe("UserLevelExamPanel", () => {
  it("excuses a lapsed sitting only with a 20-character reason", async () => {
    api.getUserLevelExam.mockResolvedValue({ retry_at: "2026-12-25T09:10:00Z", sittings: [sitting()] });
    api.excuseLevelExamSitting.mockResolvedValue({ retry_at: null, sittings: [sitting({ status: "excused", excusable: false })] });
    mount();

    expect(await screen.findByText("Lapsed")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Excuse" }));
    const confirm = () => screen.getAllByRole("button", { name: "Excuse" }).at(-1) as HTMLButtonElement;
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "app crashed" } });
    expect(confirm().disabled).toBe(true);
    fireEvent.change(box, { target: { value: "App crashed mid-exam, ticket 4821" } });
    expect(confirm().disabled).toBe(false);
    fireEvent.click(confirm());

    await waitFor(() => expect(api.excuseLevelExamSitting).toHaveBeenCalledWith("u1", "s1", "App crashed mid-exam, ticket 4821"));
    expect(await screen.findByText("Excused")).toBeTruthy();
    expect(screen.getByText("No cooldown")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Excuse" })).toBeNull();
  });

  it("offers no excuse without the permission or on a passed sitting", async () => {
    api.getUserLevelExam.mockResolvedValue({
      retry_at: null,
      sittings: [sitting({ id: "s2", status: "submitted", result_level: "A2", excusable: false })],
    });
    mount(false);
    expect(await screen.findByText("Certified A2")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Excuse" })).toBeNull();
  });

  it("labels an open sitting past its deadline as lapsed", async () => {
    api.getUserLevelExam.mockResolvedValue({ retry_at: null, sittings: [sitting({ status: "in_progress" })] });
    mount();
    expect(await screen.findByText("Lapsed")).toBeTruthy();
    expect(screen.queryByText("Open")).toBeNull();
  });

  it("says so when there is no sitting", async () => {
    api.getUserLevelExam.mockResolvedValue({ retry_at: null, sittings: [] });
    mount();
    expect(await screen.findByText("No level exam sittings")).toBeTruthy();
  });
});
