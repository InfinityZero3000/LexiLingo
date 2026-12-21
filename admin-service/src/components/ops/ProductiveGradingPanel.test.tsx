// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../../lib/i18n";
import { ProductiveGradingPanel } from "./ProductiveGradingPanel";

const api = vi.hoisted(() => ({ getProductiveGrading: vi.fn() }));
vi.mock("../../lib/opsApi", () => ({ ...api }));
vi.mock("recharts", () => {
  const Stub = () => null;
  return { BarChart: Stub, Bar: Stub, XAxis: Stub, YAxis: Stub, CartesianGrid: Stub, Tooltip: Stub, Legend: Stub, ResponsiveContainer: Stub };
});

const window_ = (over = {}) => ({
  n: 40, graded: 30, abstained: 10, skipped: {}, abstain_rate: 0.25, abstain_ci: [0.14, 0.41], abstain_reasons: { stuffing: 6, grader_unreachable: 4 },
  unreachable_rate: 0.1, pass_rate: 0.5, mean_score: 62.4, mean_latency_ms: 4200, ...over,
});
const overview = (over = {}) => ({
  mode: "shadow",
  thresholds: { window_days: 2, min_n: 20, unreachable_rate: 0.2, abstain_lower_bound: 0.4, mean_latency_ms: 20000, cooldown_hours: 12, daily_cap: 300 },
  windows: { "1d": window_(), "7d": window_(), "30d": window_({ skipped: { skipped_cap: 7 } }) },
  alert_window: window_(),
  series: [{ day: "2026-12-20", n: 40, graded: 30, abstained: 10, abstain_rate: 0.25, mean_latency_ms: 4200 }],
  by_skill_cefr: [{ skill: "writing", cefr: "B1", n: 30, mean_score: 62.4, pass_rate: 0.5 }],
  last_graded_day: "2026-12-20",
  ...over,
});

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  api.getProductiveGrading.mockReset();
});
afterEach(cleanup);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider><ProductiveGradingPanel /></I18nProvider>
    </QueryClientProvider>,
  );

describe("ProductiveGradingPanel", () => {
  it("shows mode, windows, reasons, skips and the score table", async () => {
    api.getProductiveGrading.mockResolvedValue(overview());
    mount();
    expect(await screen.findByText("Mode: Shadow (collecting)")).toBeTruthy();
    expect(screen.getByText("Daily cap: 300 (gradings per UTC day)")).toBeTruthy();
    expect(screen.getByText("stuffing: 6")).toBeTruthy();
    expect(screen.getByText("Skipped: daily cap: 7")).toBeTruthy();
    expect(screen.getByText("Writing")).toBeTruthy();
    expect(screen.getByText("No alert is firing")).toBeTruthy();
  });

  it("flags an alert that would be mailed", async () => {
    api.getProductiveGrading.mockResolvedValue(
      overview({ alert_window: window_({ n: 50, unreachable_rate: 0.5, abstain_ci: [0.5, 0.7], mean_latency_ms: 30000 }) }),
    );
    mount();
    expect(await screen.findByText("Firing now: 3")).toBeTruthy();
    expect(screen.getAllByRole("alert")).toHaveLength(3);
  });

  it("stays quiet below the minimum sample", async () => {
    api.getProductiveGrading.mockResolvedValue(overview({ alert_window: window_({ n: 5, unreachable_rate: 1 }) }));
    mount();
    expect(await screen.findByText("No alert is firing")).toBeTruthy();
  });

  it("explains an empty collection and reports a load failure", async () => {
    api.getProductiveGrading.mockResolvedValue(overview({
      windows: { "1d": window_({ n: 0 }), "7d": window_({ n: 0 }), "30d": window_({ n: 0, graded: 0, abstained: 0, abstain_rate: null, abstain_ci: null }) },
      alert_window: window_({ n: 0 }), series: [], by_skill_cefr: [], last_graded_day: null, mode: "off",
    }));
    mount();
    expect(await screen.findByText("No gradings yet")).toBeTruthy();
    expect(screen.getByText("Mode: Off")).toBeTruthy();
    cleanup();

    api.getProductiveGrading.mockRejectedValue(new Error("forbidden"));
    mount();
    expect((await screen.findByRole("alert")).textContent).toBe("forbidden");
  });
});
