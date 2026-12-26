// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../lib/i18n";
import { ProductiveLabelReportPage } from "./ProductiveLabelReportPage";

const api = vi.hoisted(() => ({ getLabelReport: vi.fn(), getNextLabelItem: vi.fn() }));
vi.mock("../lib/productiveLabelsApi", async (orig) => ({ ...(await orig<object>()), ...api }));

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  api.getLabelReport.mockReset();
  api.getLabelReport.mockResolvedValue({
    counts: { items: 0, labels: 0, unratable: 0, double_rated_items: 0, by_split: { calibration: { items: 0, labels: 0 }, holdout: { items: 0, labels: 0 } } },
    current_versions: null, agreement: null, verdict: "insufficient", reasons: [],
    thresholds: { min_labelled: 60, min_double_rated: 30, rater_kappa: 0.6, pass_score: 70 },
  });
});
afterEach(cleanup);

describe("ProductiveLabelReportPage", () => {
  it("warns a labeller away and shows the report, without ever asking for the next answer", async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <I18nProvider><ProductiveLabelReportPage /></I18nProvider>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("note").textContent).toMatch(/Do not open this page while you are labelling/);
    expect(await screen.findByText("Promotion verdict: Not enough labels")).toBeTruthy();
    expect(api.getNextLabelItem).not.toHaveBeenCalled();
  });
});
