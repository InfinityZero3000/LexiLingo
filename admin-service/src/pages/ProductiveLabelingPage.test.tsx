// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../lib/i18n";
import { ApiError } from "../lib/api";
import { ProductiveLabelingPage } from "./ProductiveLabelingPage";

const api = vi.hoisted(() => ({ getNextLabelItem: vi.fn(), submitLabelRating: vi.fn(), getLabelReport: vi.fn() }));
vi.mock("../lib/productiveLabelsApi", async (orig) => ({ ...(await orig<object>()), ...api }));
const perms = vi.hoisted(() => ({ granted: new Set<string>() }));
vi.mock("../lib/usePermissions", () => ({ usePermissions: () => ({ can: (slug: string) => perms.granted.has(slug) }) }));

const item = (id: string, answer = "I went to the park.") => ({ question_attempt_id: id, cefr: "B1", prompt: "Describe your weekend.", answer });
const report = {
  counts: { items: 1, labels: 1, unratable: 0, double_rated_items: 0, by_split: { calibration: { items: 1, labels: 1 }, holdout: { items: 0, labels: 0 } } },
  current_versions: { grader: "lesson-grader-v2", rubric: "cefr-writing-v1" },
  agreement: null,
  verdict: "insufficient",
  reasons: ["0 of 60 labelled held-out items for the current grader"],
  thresholds: { min_labelled: 60, min_double_rated: 30, rater_kappa: 0.6, pass_score: 70 },
};

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  perms.granted = new Set(["productive_labels:rate", "productive_labels:read"]);
  Object.values(api).forEach((m) => m.mockReset());
  api.getLabelReport.mockResolvedValue(report);
  api.submitLabelRating.mockResolvedValue(undefined);
});
afterEach(cleanup);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider><ProductiveLabelingPage /></I18nProvider>
    </QueryClientProvider>,
  );

const choose = (criterion: string, value: number) =>
  fireEvent.click(screen.getByRole("radiogroup", { name: criterion }).querySelectorAll("input")[value]);

describe("ProductiveLabelingPage", () => {
  it("shows the task and the answer, and nothing the rater must not see", async () => {
    api.getNextLabelItem.mockResolvedValue({ ...item("q1"), score: 4242, user_id: "secret-user", subscores: { grammar: 1 } });
    const { container } = mount();
    expect(await screen.findByText("Describe your weekend.")).toBeTruthy();
    expect(screen.getByTestId("label-answer").textContent).toBe("I went to the park.");
    expect(container.textContent).not.toMatch(/4242|secret-user|subscores/);
  });

  it("keeps submit disabled until all four criteria are chosen, then sends the scores and the note", async () => {
    api.getNextLabelItem.mockResolvedValueOnce(item("q1")).mockResolvedValue(null);
    mount();
    const submit = await screen.findByRole("button", { name: "Submit label" });
    expect((submit as HTMLButtonElement).disabled).toBe(true);
    choose("Task fulfilment", 2);
    choose("Coherence", 2);
    choose("Grammar", 3);
    expect((submit as HTMLButtonElement).disabled).toBe(true);
    choose("Vocabulary", 1);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: " a bit short " } });
    expect((submit as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(submit);
    await waitFor(() =>
      expect(api.submitLabelRating).toHaveBeenCalledWith("q1", { task_fulfilment: 2, coherence: 2, grammar: 3, vocabulary: 1, note: "a bit short" }),
    );
    expect(await screen.findByText("Nothing left to rate")).toBeTruthy();
    expect(await screen.findByText("Label saved.")).toBeTruthy();
  });

  it("an unratable answer needs no scores and sends none", async () => {
    api.getNextLabelItem.mockResolvedValueOnce(item("q1")).mockResolvedValue(null);
    mount();
    const submit = (await screen.findByRole("button", { name: "Submit label" })) as HTMLButtonElement;
    fireEvent.click(screen.getByRole("checkbox"));
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await waitFor(() => expect(api.submitLabelRating).toHaveBeenCalledWith("q1", { unratable: true, note: undefined }));
  });

  it("skip asks for the next answer and carries every skipped id in the query key", async () => {
    api.getNextLabelItem.mockImplementation(async (skip: string[]) => (skip.length === 0 ? item("q1") : skip.length === 1 ? item("q2", "Second answer") : null));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Skip" }));
    expect(await screen.findByText("Second answer")).toBeTruthy();
    expect(api.getNextLabelItem).toHaveBeenLastCalledWith(["q1"]);
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(await screen.findByText("Nothing left to rate")).toBeTruthy();
    expect(api.getNextLabelItem).toHaveBeenLastCalledWith(["q1", "q2"]);
    expect(api.submitLabelRating).not.toHaveBeenCalled();
  });

  it("a second rating of the same answer says so and loads the next one", async () => {
    api.getNextLabelItem.mockResolvedValue(item("q1"));
    api.submitLabelRating.mockRejectedValue(new ApiError("conflict", 409));
    mount();
    fireEvent.click(await screen.findByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Submit label" }));
    expect(await screen.findByText("You already rated this answer.")).toBeTruthy();
  });

  it("without the rate permission the card is hidden and the report stays", async () => {
    perms.granted = new Set(["productive_labels:read"]);
    mount();
    expect(await screen.findByText("Labelling results")).toBeTruthy();
    expect(api.getNextLabelItem).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Submit label" })).toBeNull();
  });

  it("without the read permission the report is not requested", async () => {
    perms.granted = new Set(["productive_labels:rate"]);
    api.getNextLabelItem.mockResolvedValue(null);
    mount();
    expect(await screen.findByText("Nothing left to rate")).toBeTruthy();
    expect(api.getLabelReport).not.toHaveBeenCalled();
  });
});
