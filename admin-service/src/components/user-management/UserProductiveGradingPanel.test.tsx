// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../../lib/i18n";
import { UserProductiveGradingPanel } from "./UserProductiveGradingPanel";

const api = vi.hoisted(() => ({ getUserProductiveGrading: vi.fn() }));
vi.mock("../../lib/userSupportApi", () => ({ ...api }));

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  api.getUserProductiveGrading.mockReset();
});
afterEach(cleanup);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider><UserProductiveGradingPanel userId="u1" /></I18nProvider>
    </QueryClientProvider>,
  );

describe("UserProductiveGradingPanel", () => {
  it("shows per-skill figures and the latest results without any answer text", async () => {
    api.getUserProductiveGrading.mockResolvedValue({
      retention_days: 180,
      skills: [{ skill: "writing", graded: 4, abstained: 1, mean_score: 66.5, pass_rate: 0.5, last_graded_at: "2026-12-20T09:00:00Z" }],
      recent: [
        { skill: "writing", graded_at: "2026-12-20T09:00:00Z", outcome: "graded", score: 82, passed: true },
        { skill: "writing", graded_at: "2026-12-19T09:00:00Z", outcome: "stuffing", score: null, passed: null },
      ],
    });
    mount();
    expect((await screen.findAllByText("Writing")).length).toBeGreaterThan(0);
    expect(screen.getByText("66.5")).toBeTruthy();
    expect(screen.getByText("82 / 100")).toBeTruthy();
    expect(screen.getByText("Abstained: stuffing")).toBeTruthy();
    expect(screen.getByText("Grades older than 180 days are cleared.")).toBeTruthy();
  });

  it("says so when nothing is held for the learner", async () => {
    api.getUserProductiveGrading.mockResolvedValue({ retention_days: 180, skills: [], recent: [] });
    mount();
    expect(await screen.findByText("No graded answers held for this learner")).toBeTruthy();
  });

  it("reports a load failure", async () => {
    api.getUserProductiveGrading.mockRejectedValue(new Error("not found"));
    mount();
    expect((await screen.findByRole("alert")).textContent).toBe("not found");
  });
});
