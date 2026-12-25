// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../lib/i18n";
import { ProductiveLabelReportPanel } from "./ProductiveLabelReportPanel";

const api = vi.hoisted(() => ({ getLabelReport: vi.fn() }));
vi.mock("../lib/productiveLabelsApi", async (orig) => ({ ...(await orig<object>()), ...api }));

const agreement = (over = {}) => ({
  n: 64, rater_kappa: null, double_rated: 0, rater_disagreements: 0, mae: 4.2, mae_ci: [3, 5], kappa_vs_human: 0.81, human_fails: 12,
  false_passes: 1, false_pass_rate: 0.08, false_pass_ci: [0, 0.3], gates: { mae: true, kappa: true, false_pass: null }, verdict: "inconclusive; keep shadow", ...over,
});
const report = (over = {}) => ({
  counts: { items: 70, labels: 70, unratable: 3, double_rated_items: 0, by_split: { calibration: { items: 50, labels: 50 }, holdout: { items: 20, labels: 20 } } },
  current_versions: { grader: "lesson-grader-v2", rubric: "cefr-writing-v1" },
  agreement: agreement(),
  verdict: "inconclusive",
  reasons: ["0 of 30 items rated by two people"],
  thresholds: { min_labelled: 60, min_double_rated: 30, rater_kappa: 0.6, pass_score: 70 },
  ...over,
});

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  api.getLabelReport.mockReset();
});
afterEach(cleanup);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider><ProductiveLabelReportPanel /></I18nProvider>
    </QueryClientProvider>,
  );

describe("ProductiveLabelReportPanel", () => {
  it("shows the verdict, the counts and the agreement with the gates", async () => {
    api.getLabelReport.mockResolvedValue(report());
    mount();
    expect(await screen.findByText("Promotion verdict: Inconclusive")).toBeTruthy();
    expect(screen.getByText("Current held-out set: 64 of 60 labels")).toBeTruthy();
    expect(screen.getByText("Current grader: lesson-grader-v2 · cefr-writing-v1")).toBeTruthy();
    expect(screen.getByText("0 of 30 items rated by two people")).toBeTruthy();
    expect(screen.getByText("4.2")).toBeTruthy();
    expect(screen.getByText("1/12")).toBeTruthy();
    expect(screen.getByText("not enough data")).toBeTruthy();
  });

  it("says agreement between raters is not measurable when only one person rated", async () => {
    api.getLabelReport.mockResolvedValue(report());
    mount();
    expect((await screen.findByText(/agreement between raters is not measurable/)).textContent).toMatch(/cannot pass/);
    expect(screen.getByText("Not measurable yet")).toBeTruthy();
  });

  it("does not claim a single rater once two people have rated", async () => {
    api.getLabelReport.mockResolvedValue(
      report({ counts: { ...report().counts, double_rated_items: 31 }, agreement: agreement({ rater_kappa: 0.71, double_rated: 31 }), verdict: "passed", reasons: [] }),
    );
    mount();
    expect(await screen.findByText("Promotion verdict: Passed")).toBeTruthy();
    expect(screen.queryByText(/not measurable/)).toBeNull();
    expect(screen.getByText("0.71")).toBeTruthy();
  });

  it("with nothing graded yet there is no agreement block and no single-rater warning", async () => {
    api.getLabelReport.mockResolvedValue(
      report({ counts: { items: 0, labels: 0, unratable: 0, double_rated_items: 0, by_split: { calibration: { items: 0, labels: 0 }, holdout: { items: 0, labels: 0 } } }, current_versions: null, agreement: null, verdict: "insufficient", reasons: ["no graded writing answers yet"] }),
    );
    mount();
    expect(await screen.findByText("Promotion verdict: Not enough labels")).toBeTruthy();
    expect(screen.getByText("No written answer has been graded yet.")).toBeTruthy();
    expect(screen.queryByText(/Grader against people/)).toBeNull();
    expect(screen.queryByText(/Only one rater/)).toBeNull();
  });

  it("shows an error when the report cannot load", async () => {
    api.getLabelReport.mockRejectedValue(new Error("boom"));
    mount();
    expect((await screen.findByRole("alert")).textContent).toBe("Could not load the labelling report.");
  });
});
