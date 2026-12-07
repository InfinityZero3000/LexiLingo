// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { EnhancedAdminDashboard } from "./EnhancedAdminDashboard";
import { I18nProvider } from "../lib/i18n";

const rbac = vi.hoisted(() => ({ getDashboardStats: vi.fn(), getMyPermissions: vi.fn() }));
vi.mock("../lib/rbacApi", async (orig) => ({ ...(await orig<object>()), ...rbac }));
vi.mock("../lib/auth", async (orig) => ({ ...(await orig<object>()), authStore: { accessToken: "token" } }));
vi.mock("../lib/analyticsApi", () => ({
  getDashboardKPIs: vi.fn().mockResolvedValue({ data: null }),
  getUserGrowth: vi.fn().mockResolvedValue({ data: [] }),
  getEngagement: vi.fn().mockResolvedValue({ data: [] }),
  getCoursePopularity: vi.fn().mockResolvedValue({ data: [] }),
  getCompletionFunnel: vi.fn().mockResolvedValue({ data: [] }),
}));
vi.mock("../components/dashboard/UserGrowthChart", () => ({ UserGrowthChart: () => null }));
vi.mock("../components/dashboard/EngagementChart", () => ({ EngagementChart: () => null }));
vi.mock("../components/dashboard/CoursePopularityChart", () => ({ CoursePopularityChart: () => null }));
vi.mock("../components/dashboard/CompletionFunnelChart", () => ({ CompletionFunnelChart: () => null }));

const stats = {
  dashboard: { recent_actions: [{ action: "login", resource_type: "auth", created_at: "2026-12-06T13:21:00Z" }] },
};

const renderDashboard = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <MemoryRouter>
          <EnhancedAdminDashboard />
        </MemoryRouter>
      </I18nProvider>
    </QueryClientProvider>,
  );

afterEach(() => {
  cleanup();
  rbac.getDashboardStats.mockReset();
  rbac.getMyPermissions.mockReset();
});

describe("EnhancedAdminDashboard recent activity", () => {
  it("links to the full audit log for an admin who may read it", async () => {
    rbac.getDashboardStats.mockResolvedValue(stats);
    rbac.getMyPermissions.mockResolvedValue({ all: false, permissions: ["rbac:read"] });
    renderDashboard();
    const link = await screen.findByRole("link", { name: /^(See all|Xem tất cả)$/ });
    expect(link.getAttribute("href")).toBe("/admin/logs");
  });

  it("hides the link from an admin without rbac:read", async () => {
    rbac.getDashboardStats.mockResolvedValue(stats);
    rbac.getMyPermissions.mockResolvedValue({ all: false, permissions: ["courses:read"] });
    renderDashboard();
    expect(await screen.findByText("login")).toBeTruthy();
    await vi.waitFor(() => expect(rbac.getMyPermissions).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByRole("link", { name: /^(See all|Xem tất cả)$/ })).toBeNull();
  });
});
