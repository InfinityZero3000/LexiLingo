// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../lib/i18n";
import { LearningOutcomesPanel } from "./LearningOutcomesPanel";

const api = vi.hoisted(() => ({ getLearningOutcomes: vi.fn() }));
vi.mock("../lib/analyticsApi", () => ({ ...api }));

const retention = (over = {}) => ({ n: 10, correct: 8, rate: 0.8, ci_low: 0.4902, ci_high: 0.9433, unknown: 0, learners: 4, ...over });

const payload = (over = {}) => ({
  window: { since: "2026-09-10T00:00:00Z", until: "2026-12-10T00:00:00Z" },
  learners: 4,
  active_learners: 9,
  observations: 120,
  delayed_retention: retention(),
  weekly: [{ week_start: "2026-11-09", ...retention({ n: 3, correct: 3, rate: 1, ci_low: 0.44, ci_high: 1 }) }],
  err_k: { "1": 0.4, "2": 0.25 },
  source_data_since: "2026-12-10T08:00:00Z",
  ...over,
});

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  api.getLearningOutcomes.mockReset();
});
afterEach(cleanup);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <LearningOutcomesPanel days={90} />
      </I18nProvider>
    </QueryClientProvider>,
  );

describe("LearningOutcomesPanel", () => {
  it("shows the rate with its interval, ERR_k, the weekly rows and the small-sample warning", async () => {
    api.getLearningOutcomes.mockResolvedValue(payload({ delayed_retention: retention({ unknown: 5, awaiting: 12 }) }));
    mount();
    expect(await screen.findByText(/80\.0% \(95% CI 49\.0% – 94\.3%\)/)).toBeTruthy();
    expect(screen.getByText(/10 reviews from 4 learners/)).toBeTruthy();
    expect(screen.getByText(/5 reviews of unknown source/)).toBeTruthy();
    expect(screen.getByText(/12 concepts were seen less than 7 days ago/)).toBeTruthy();
    expect(screen.getByText(/k=1: 40\.0% · k=2: 25\.0%/)).toBeTruthy();
    expect(screen.getByText("2026-11-09")).toBeTruthy();
    expect(screen.getByText(/not yet reliable/)).toBeTruthy();
    expect(screen.getByText(/too few to rely on/)).toBeTruthy();
    expect(screen.getByText(/source has been recorded since 2026-12-10/)).toBeTruthy();
    expect(api.getLearningOutcomes).toHaveBeenCalledWith(90);
  });

  it("drops the warning once there are enough reviews", async () => {
    api.getLearningOutcomes.mockResolvedValue(payload({ delayed_retention: retention({ n: 40, correct: 30, rate: 0.75 }) }));
    mount();
    expect(await screen.findByText(/75\.0% \(95% CI/)).toBeTruthy();
    expect(screen.queryByText(/not yet reliable/)).toBeNull();
  });

  it("shows a dash and an explanation when nothing qualifies yet", async () => {
    api.getLearningOutcomes.mockResolvedValue(
      payload({ delayed_retention: retention({ n: 0, correct: 0, rate: null, ci_low: null, ci_high: null }), weekly: [], err_k: {}, source_data_since: null }),
    );
    mount();
    expect(await screen.findByText(/No objectively graded review/)).toBeTruthy();
    expect(screen.getByText("—")).toBeTruthy();
    expect(screen.queryByText(/not yet reliable/)).toBeNull();
  });

  it("shows the error", async () => {
    api.getLearningOutcomes.mockRejectedValue(new Error("boom"));
    mount();
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("boom"));
  });
});
