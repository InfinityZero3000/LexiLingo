// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { ApiError } from "../lib/api";
import { KgPrerequisitesPage } from "./KgPrerequisitesPage";

const api = vi.hoisted(() => ({
  listKgEdges: vi.fn(),
  listKgFileEdges: vi.fn(),
  getKgCoverage: vi.fn(),
  searchKgConcepts: vi.fn(),
  proposeKgEdge: vi.fn(),
  approveKgEdge: vi.fn(),
  rejectKgEdge: vi.fn(),
  retireKgEdge: vi.fn(),
}));
vi.mock("../lib/kgPrerequisitesApi", async (orig) => ({ ...(await orig<object>()), ...api }));
const perms = vi.hoisted(() => ({ allowed: true }));
vi.mock("../lib/usePermissions", () => ({ usePermissions: () => ({ can: () => perms.allowed }) }));

const edge = (over: object) => ({
  id: "e1",
  prerequisite_id: "concept:grammar.present_simple",
  dependent_id: "concept:grammar.past_simple",
  prerequisite_title: "Present simple",
  dependent_title: "Past simple",
  prerequisite_level: "A1",
  dependent_level: "A2",
  status: "proposed",
  rationale: "Learners need the present tense before contrasting it with the past.",
  proposed_by_name: "Lan",
  reviewed_by_name: null,
  reviewed_at: null,
  review_note: null,
  created_at: "2026-12-01T10:00:00Z",
  ...over,
});

const counts = { proposed: 2, approved: 5, rejected: 1, retired: 3 };

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  perms.allowed = true;
  Object.values(api).forEach((m) => m.mockReset());
  api.listKgEdges.mockImplementation(async ({ status }: { status?: string } = {}) => ({
    items: status === "proposed" ? [edge({}), edge({ id: "e2", prerequisite_title: null, dependent_title: null, prerequisite_level: null })] : [],
    total: status === "proposed" ? 2 : 0,
    counts,
  }));
  api.listKgFileEdges.mockResolvedValue([edge({ id: "f1", status: "file" })]);
  api.getKgCoverage.mockResolvedValue([
    { id: "concept:grammar.a", title: "A", prerequisites_file: 1, prerequisites_approved: 0 },
    { id: "concept:grammar.b", title: "B", prerequisites_file: 0, prerequisites_approved: 0 },
  ]);
  api.searchKgConcepts.mockResolvedValue([]);
});
afterEach(cleanup);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <ConfirmProvider>
          <KgPrerequisitesPage />
        </ConfirmProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );

describe("KgPrerequisitesPage", () => {
  it("shows counts, tabs, direction and coverage from the API", async () => {
    mount();
    expect(await screen.findAllByText("Present simple")).toHaveLength(1);
    expect(screen.getByRole("tab", { name: "Proposed (2)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Approved (5)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Rejected / retired (4)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Shipped in KG (1)" })).toBeTruthy();
    await waitFor(() => expect(screen.getByText("1/2")).toBeTruthy());
    expect(screen.getByRole("group", { name: "Present simple must be mastered before Past simple" })).toBeTruthy();
    expect(screen.getAllByText("Learn first").length).toBeGreaterThan(0);
    expect(screen.getByText("No prerequisite")).toBeTruthy();
  });

  it("offers approve and reject on a proposal, and no retire", async () => {
    mount();
    await screen.findByText("Present simple");
    expect(screen.getAllByRole("button", { name: /^Approve:/ })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: /^Reject:/ })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /^Retire:/ })).toBeNull();
  });

  it("hides review and propose actions without permission", async () => {
    perms.allowed = false;
    mount();
    await screen.findByText("Present simple");
    expect(screen.queryByRole("button", { name: /^Approve:/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Propose edge" })).toBeNull();
  });

  it("shows an empty state for a tab with nothing in it", async () => {
    mount();
    await screen.findByText("Present simple");
    fireEvent.click(screen.getByRole("tab", { name: /^Approved/ }));
    expect(await screen.findByText("No approved edges yet")).toBeTruthy();
  });

  it("lists shipped edges read-only", async () => {
    mount();
    await screen.findByText("Present simple");
    fireEvent.click(screen.getByRole("tab", { name: /^Shipped/ }));
    expect(await screen.findByText("Shipped")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Approve:/ })).toBeNull();
  });

  it("shows an error with retry when the list fails", async () => {
    api.listKgEdges.mockImplementation(async ({ pageSize }: { pageSize?: number } = {}) => {
      if (pageSize === 1) return { items: [], total: 0, counts };
      throw new Error("down");
    });
    mount();
    expect(await screen.findByText("Could not load prerequisite edges.")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Retry/ }).length).toBeGreaterThan(0);
  });

  it("requires a reason to reject, keeps the dialog open and shows a translated refusal", async () => {
    api.rejectKgEdge.mockRejectedValue(new ApiError("raw", 409, { error: { details: { reason: "invalid_transition" } } }));
    mount();
    await screen.findByText("Present simple");
    fireEvent.click(screen.getAllByRole("button", { name: /^Reject:/ })[0]);
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject edge" }));
    expect(await within(dialog).findByText(/at least 10 characters so the next reviewer/)).toBeTruthy();
    expect(api.rejectKgEdge).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Direction is reversed here." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject edge" }));
    expect(await within(dialog).findByText(/already reviewed/)).toBeTruthy();
    expect(api.rejectKgEdge).toHaveBeenCalledWith("e1", "Direction is reversed here.");
  });

  it("approves with no note and reports it", async () => {
    api.approveKgEdge.mockResolvedValue(edge({ status: "approved" }));
    mount();
    await screen.findByText("Present simple");
    fireEvent.click(screen.getAllByRole("button", { name: /^Approve:/ })[0]);
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Approve edge" }));
    await waitFor(() => expect(api.approveKgEdge).toHaveBeenCalledWith("e1", ""));
    expect(await screen.findByText("Edge approved.")).toBeTruthy();
  });

  it("refuses to propose without a rationale of 20 characters and counts as you type", async () => {
    mount();
    await screen.findByText("Present simple");
    fireEvent.click(screen.getByRole("button", { name: "Propose edge" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("A is a prerequisite of B: learners should master A before B.")).toBeTruthy();
    fireEvent.change(within(dialog).getByRole("textbox", { name: /Why must A come before B/ }), { target: { value: "too short" } });
    expect(within(dialog).getByText("9/20 characters minimum")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Propose edge" }));
    expect(await within(dialog).findByText("Choose the prerequisite concept.")).toBeTruthy();
    expect(within(dialog).getByText("Write at least 20 characters of rationale.")).toBeTruthy();
    expect(api.proposeKgEdge).not.toHaveBeenCalled();
  });

  it("opens a prefilled proposal from the coverage panel", async () => {
    mount();
    await screen.findByText("Present simple");
    fireEvent.click(await screen.findByRole("button", { name: "Propose a prerequisite for B" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("concept:grammar.b")).toBeTruthy();
  });
});
