// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { AiQualityDashboardPage } from "./AiQualityDashboardPage";

const api = vi.hoisted(() => ({ getAiQualitySummary: vi.fn() }));
vi.mock("../lib/aiQualityApi", async (orig) => ({ ...(await orig<object>()), ...api }));

afterEach(() => {
  cleanup();
  api.getAiQualitySummary.mockReset();
});

describe("AiQualityDashboardPage", () => {
  it("shows the failure, not the empty state, when the metrics cannot be loaded", async () => {
    api.getAiQualitySummary.mockRejectedValue(new Error("Forbidden"));
    render(<I18nProvider><AiQualityDashboardPage /></I18nProvider>);
    expect(await screen.findByText("Forbidden")).toBeTruthy();
    expect(screen.queryByText("No AI audit events yet")).toBeNull();
  });

  it("still shows the empty state when the request worked and there are no events", async () => {
    api.getAiQualitySummary.mockResolvedValue({ summary: { total_events: 0 } });
    render(<I18nProvider><AiQualityDashboardPage /></I18nProvider>);
    expect(await screen.findByText("No AI audit events yet")).toBeTruthy();
  });
});
