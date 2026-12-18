// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { CoursePublishDialog } from "./CoursePublishDialog";
import { LessonEvidencePanel } from "./LessonEvidencePanel";
import { GenerationEvidence } from "./GenerationEvidence";
import type { PublishReadiness } from "../lib/contentEvidence";

const api = vi.hoisted(() => ({
  getPublishReadiness: vi.fn(),
  publishCourse: vi.fn(),
  reviewLesson: vi.fn(),
  reviewCourseLessons: vi.fn(),
}));
vi.mock("../lib/adminApi", async (orig) => ({ ...(await orig<object>()), ...api }));

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  Object.values(api).forEach((fn) => fn.mockReset());
});
afterEach(cleanup);

const wrap = (node: React.ReactNode) => render(<I18nProvider>{node}</I18nProvider>);

const readiness = (over: Partial<PublishReadiness> = {}): PublishReadiness => ({
  course_id: "c1",
  lesson_count: 2,
  checks: [
    { id: "review", label: "r", passed: true, overridable: false, issue_count: 0 },
    { id: "level_fit", label: "l", passed: false, overridable: true, issue_count: 1 },
  ],
  blockers: [],
  overridable: [{ check: "level_fit", message: "too hard for A1" }],
  level_fit: { declared: "A1", verdict: "too_hard", listed: 120, unlisted: 30, above_share: 0.2, near_or_above_share: 0.5 },
  ready: false,
  publish_history: [],
  ...over,
});

describe("CoursePublishDialog", () => {
  it("keeps Publish disabled until a 20-character reason is given, then sends it as an override", async () => {
    api.getPublishReadiness.mockResolvedValue({ success: true, data: readiness() });
    api.publishCourse.mockResolvedValue({ success: true });
    const onPublished = vi.fn();
    wrap(<CoursePublishDialog courseId="c1" title="Course" onClose={() => {}} onPublished={onPublished} />);

    const publish = await screen.findByRole("button", { name: "Publish course" });
    expect((publish as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/too hard for A1/)).toBeTruthy();

    const reason = "Beginner course on purpose, stretch words are glossed.";
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "too short" } });
    expect((publish as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: reason } });
    expect((publish as HTMLButtonElement).disabled).toBe(false);

    fireEvent.click(publish);
    await waitFor(() => expect(api.publishCourse).toHaveBeenCalledWith("c1", { level_fit: reason }));
    await waitFor(() => expect(onPublished).toHaveBeenCalled());
  });

  it("never enables Publish while a blocker stands and asks for no reason it cannot use", async () => {
    api.getPublishReadiness.mockResolvedValue({
      success: true,
      data: readiness({ blockers: [{ check: "review", message: "lesson X is not approved" }], overridable: [] }),
    });
    wrap(<CoursePublishDialog courseId="c1" title="Course" onClose={() => {}} onPublished={() => {}} />);

    expect(await screen.findByText("lesson X is not approved")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Publish course" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("approves the clean lessons in one click, reloads the gate and lists what stays for individual review", async () => {
    const waiting = readiness({
      checks: [{ id: "review", label: "r", passed: false, overridable: false, issue_count: 2 }],
      blockers: [{ check: "review", message: "2 lessons are not approved" }],
      overridable: [],
    });
    api.getPublishReadiness.mockResolvedValueOnce({ success: true, data: waiting });
    api.getPublishReadiness.mockResolvedValueOnce({
      success: true,
      data: { ...waiting, blockers: [{ check: "review", message: "1 lesson is not approved" }] },
    });
    api.reviewCourseLessons.mockResolvedValue({
      success: true,
      data: {
        approved: ["l1"],
        skipped: [{ lesson_id: "l2", title: "Flagged lesson", reason: "unacknowledged_flags", exercise_ids: ["e1"] }],
      },
    });
    wrap(<CoursePublishDialog courseId="c1" title="Course" onClose={() => {}} onPublished={() => {}} />);

    fireEvent.click(await screen.findByRole("button", { name: "Approve clean lessons" }));

    await waitFor(() => expect(api.reviewCourseLessons).toHaveBeenCalledWith("c1"));
    expect(await screen.findByText(/1 lessons approved, 1 still need individual review/)).toBeTruthy();
    expect(screen.getByText(/Flagged lesson: has warnings to confirm one by one/)).toBeTruthy();
    await waitFor(() => expect(api.getPublishReadiness).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("1 lesson is not approved")).toBeTruthy();
  });

  it("offers no bulk review when every lesson is already reviewed", async () => {
    api.getPublishReadiness.mockResolvedValue({ success: true, data: readiness() });
    wrap(<CoursePublishDialog courseId="c1" title="Course" onClose={() => {}} onPublished={() => {}} />);

    await screen.findByRole("button", { name: "Publish course" });
    expect(screen.queryByRole("button", { name: "Approve clean lessons" })).toBeNull();
  });
});

describe("LessonEvidencePanel", () => {
  const provenance = {
    origin: "ai_admin_draft" as const,
    model: "qwen-x",
    prompt_version: "exercise-gen-v1",
    human_edited: true,
    verification: { status: "verified", exercises: { a: "verified", b: "edited" } },
  };

  it("shows origin, model, edit-after-verification and approves through the API", async () => {
    api.reviewLesson.mockResolvedValue({ success: true, data: { review_status: "approved" } });
    const onReviewChange = vi.fn();
    wrap(
      <LessonEvidencePanel
        lessonId="l1"
        provenance={provenance}
        exercises={[{ id: "a" }, { id: "b" }]}
        reviewStatus="needs_review"
        dirty={false}
        onReviewChange={onReviewChange}
      />,
    );
    expect(screen.getByText("AI (admin draft)")).toBeTruthy();
    expect(screen.getByText(/qwen-x/)).toBeTruthy();
    expect(screen.getByText("Edited after verification")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Approve lesson" }));
    await waitFor(() => expect(api.reviewLesson).toHaveBeenCalledWith("l1", true, []));
    await waitFor(() => expect(onReviewChange).toHaveBeenCalledWith("approved"));
  });

  it("approves a flagged lesson only after each flagged exercise is ticked", async () => {
    api.reviewLesson.mockResolvedValue({ success: true, data: { review_status: "approved" } });
    wrap(
      <LessonEvidencePanel
        lessonId="l1"
        provenance={{ ...provenance, verification: { ...provenance.verification, flags: { b: ["off topic"] } } }}
        exercises={[{ id: "a" }, { id: "b", question: "I {blank} rice." }]}
        reviewStatus="needs_review"
        dirty={false}
        onReviewChange={() => {}}
      />,
    );
    const approve = screen.getByRole("button", { name: "Approve lesson" }) as HTMLButtonElement;
    expect(approve.disabled).toBe(true);
    expect(screen.getByText("off topic")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(approve.disabled).toBe(false);
    fireEvent.click(approve);
    await waitFor(() => expect(api.reviewLesson).toHaveBeenCalledWith("l1", true, ["b"]));
  });

  it("will not approve unsaved changes", () => {
    wrap(
      <LessonEvidencePanel lessonId="l1" provenance={null} exercises={[]} reviewStatus="needs_review" dirty onReviewChange={() => {}} />,
    );
    expect((screen.getByRole("button", { name: "Approve lesson" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("GenerationEvidence", () => {
  it("labels a template fallback and unverified keys", () => {
    wrap(<GenerationEvidence lesson={{ generation_mode: "template" }} />);
    expect(screen.getByText("Template fallback")).toBeTruthy();
    expect(screen.getByText("Answer keys not verified")).toBeTruthy();
  });
});
