// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { ApiError } from "../lib/api";
import { QuestionReviewQueue, keyOf } from "./QuestionReviewQueue";

const api = vi.hoisted(() => ({ listQuestions: vi.fn(), reviewQuestion: vi.fn() }));
vi.mock("../lib/adminApi", () => ({ ...api }));

const draft = (over = {}) => ({
  id: "d1",
  prompt: "Had the board ___ the risk, it would have acted.",
  question_type: "mcq",
  options: ["foreseen", "foresee", "foreseeing", "to foresee"],
  answer: { correct: "foreseen" },
  explanation: "Inverted third conditional.",
  difficulty_level: "C2",
  is_active: false,
  review_state: "needs_review",
  content_hash: "h-d1",
  provenance: {
    origin: "ai",
    blueprint: { level: "C2", kind: "grammar", focus: "fronting and inversion" },
    verification: { original_pick: "foreseen", shuffled_pick: "foresee", accepted_options: ["foreseen"] },
    lint_warnings: ["negative question (NOT/EXCEPT)"],
  },
  ...over,
});

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  Object.values(api).forEach((fn) => fn.mockReset());
  api.listQuestions.mockResolvedValue({ data: [draft()] });
  api.reviewQuestion.mockResolvedValue({ success: true });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const mount = (onChanged = vi.fn()) => {
  render(
    <I18nProvider>
      <QuestionReviewQueue onChanged={onChanged} />
    </I18nProvider>,
  );
  return onChanged;
};

describe("review queue", () => {
  it("asks the server for the drafts and shows everything a reviewer needs", async () => {
    mount();
    const card = await screen.findByTestId("review-d1");
    expect(api.listQuestions).toHaveBeenCalledWith({ review_state: "needs_review", limit: 50 });
    const view = within(card);
    expect(view.getByText(/Had the board/)).toBeTruthy();
    expect(view.getByText("foreseen (Key)")).toBeTruthy();
    expect(view.getByText(/Target: grammar \/ fronting and inversion/)).toBeTruthy();
    expect(view.getByText("Blind pick (stored order): foreseen ✓")).toBeTruthy();
    expect(view.getByText("Blind pick (shuffled): foresee")).toBeTruthy();
    expect(view.getByText("Options an editor accepts: foreseen")).toBeTruthy();
    expect(view.getByText(/negative question/)).toBeTruthy();
  });

  it("shows only rows still waiting, and says so when none are", async () => {
    api.listQuestions.mockResolvedValue({ data: [draft({ review_state: "approved" }), draft({ id: "h", review_state: null })] });
    mount();
    expect(await screen.findByText("Nothing is waiting for review.")).toBeTruthy();
  });

  it("approves, reloads the queue and tells the page", async () => {
    api.listQuestions.mockResolvedValueOnce({ data: [draft()] }).mockResolvedValueOnce({ data: [] });
    const onChanged = mount();
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() => expect(api.reviewQuestion).toHaveBeenCalledWith("d1", { decision: "approve", expected_hash: "h-d1" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(await screen.findByText("Nothing is waiting for review.")).toBeTruthy();
  });

  it("will not reject without a reason of 20 characters", async () => {
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Reject" }));
    const confirm = screen.getByRole("button", { name: "Confirm rejection" }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Reason for rejecting/), { target: { value: "too short" } });
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Reason for rejecting/), { target: { value: "Two options fit the gap in formal prose." } });
    expect(confirm.disabled).toBe(false);
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(api.reviewQuestion).toHaveBeenCalledWith("d1", { decision: "reject", reason: "Two options fit the gap in formal prose." }),
    );
  });

  it("explains a refusal in the admin's words and keeps the question queued", async () => {
    api.reviewQuestion.mockRejectedValue(
      new ApiError("Service Unavailable", 503, { error: { details: { reason: "lint_unavailable" } } }),
    );
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/did not answer; nothing was approved/)).toBeTruthy();
    expect(screen.getByTestId("review-d1")).toBeTruthy();

    api.reviewQuestion.mockRejectedValue(
      new ApiError("blocked", 422, { error: { details: { reason: "lint_blocking", blocking: ["two options are the same"] } } }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/block this question: two options are the same/)).toBeTruthy();
  });
});

describe("keyOf", () => {
  it("reads every answer shape the bank keeps", () => {
    const row = draft() as any;
    expect(keyOf(row)).toBe("foreseen");
    expect(keyOf({ ...row, answer: "foresee" })).toBe("foresee");
    expect(keyOf({ ...row, answer: 2 })).toBe("foreseeing");
    expect(keyOf({ ...row, answer: ["foreseen"] })).toBe("foreseen");
    expect(keyOf({ ...row, answer: null })).toBe("");
  });
});
