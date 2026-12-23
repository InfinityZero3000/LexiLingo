// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { LessonsPage } from "./LessonsPage";

const api = vi.hoisted(() => ({
  listLessonsAdmin: vi.fn(),
  listCoursesAdmin: vi.fn(),
  listUnitsAdmin: vi.fn(),
  createLesson: vi.fn(),
  updateLesson: vi.fn(),
  deleteLesson: vi.fn(),
  generateLessonExercises: vi.fn(),
  updateLessonContent: vi.fn(),
  getLessonDetail: vi.fn(),
}));
vi.mock("../lib/adminApi", async (orig) => ({ ...(await orig<object>()), ...api }));

const lesson = (id: string, title: string, exercise_count: number, over = {}) => ({
  id, unit_id: "u1", title, description: null, order_index: 0, lesson_type: "lesson",
  xp_reward: 10, pass_threshold: 80, total_exercises: exercise_count, exercise_count,
  prerequisites: [], created_at: "", updated_at: "", ...over,
});
const drafts = (id: string) => ({ success: true, data: { exercises: [{ id: `x_${id}` }] } });

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  Object.values(api).forEach((fn) => fn.mockReset());
  api.listCoursesAdmin.mockResolvedValue({ data: { courses: [] } });
  api.listUnitsAdmin.mockResolvedValue({ data: [] });
  api.listLessonsAdmin.mockResolvedValue({
    data: [lesson("a", "Alpha", 0, { estimated_minutes: 25 }), lesson("b", "Beta", 3), lesson("c", "Gamma", 0), lesson("d", "Delta", 0)],
  });
  api.updateLessonContent.mockResolvedValue({ success: true });
  api.getLessonDetail.mockImplementation(async (id: string) => ({ data: { content: { exercises: [] }, content_hash: `h_${id}` } }));
});
afterEach(cleanup);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <ConfirmProvider>
          <MemoryRouter initialEntries={["/admin/lessons"]}>
            <Routes>
              <Route path="/admin/lessons" element={<LessonsPage />} />
            </Routes>
          </MemoryRouter>
        </ConfirmProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );

const bulkButton = () => screen.findByRole("button", { name: "Generate for 3 empty lessons" });

describe("LessonsPage bulk AI generation", () => {
  it("targets only empty lessons, generates then saves each, and survives one failure", async () => {
    api.generateLessonExercises.mockImplementation(async (id: string) => {
      if (id === "c") throw Object.assign(new Error("AI could not produce"), { status: 502 });
      return drafts(id);
    });
    mount();
    fireEvent.click(await bulkButton());
    fireEvent.click(await screen.findByRole("button", { name: "Generate and save" }));

    await screen.findByText(/Exercises generated for 2 lessons/);
    expect(api.generateLessonExercises.mock.calls.map((c) => c[0])).toEqual(["a", "c", "d"]);
    expect(api.updateLessonContent.mock.calls).toEqual([
      ["a", [{ id: "x_a" }], 25, null, "h_a"],
      ["d", [{ id: "x_d" }], 10, null, "h_d"],
    ]);
    expect(screen.getByText(/Could not generate for 1 lessons/)).toBeTruthy();
    expect(screen.getByText("Gamma: AI could not produce")).toBeTruthy();
    expect(api.listLessonsAdmin).toHaveBeenCalledTimes(2);
  });

  it("does nothing when the confirmation is cancelled", async () => {
    mount();
    fireEvent.click(await bulkButton());
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Generate and save" })).toBeNull());
    expect(api.generateLessonExercises).not.toHaveBeenCalled();
    expect(api.updateLessonContent).not.toHaveBeenCalled();
  });

  it("stops after the current lesson", async () => {
    let release: (v: unknown) => void = () => {};
    api.generateLessonExercises.mockImplementationOnce(() => new Promise((r) => { release = r; }));
    mount();
    fireEvent.click(await bulkButton());
    fireEvent.click(await screen.findByRole("button", { name: "Generate and save" }));
    expect((await screen.findByRole("status")).textContent).toContain("1 / 3 — Alpha");
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    release(drafts("a"));
    await screen.findByText(/Stopped — 1 lessons were generated/);
    expect(api.generateLessonExercises).toHaveBeenCalledTimes(1);
    expect(api.updateLessonContent).toHaveBeenCalledTimes(1);
  });

  it("skips a lesson that was filled after the page loaded", async () => {
    api.getLessonDetail.mockImplementation(async (id: string) => ({
      data: { content: { exercises: id === "c" ? [{ id: "someone-else" }] : [] } },
    }));
    api.generateLessonExercises.mockImplementation(async (id: string) => drafts(id));
    mount();
    fireEvent.click(await bulkButton());
    fireEvent.click(await screen.findByRole("button", { name: "Generate and save" }));

    await screen.findByText(/Exercises generated for 2 lessons/);
    expect(screen.getByText("Skipped 1 lessons that already have exercises.")).toBeTruthy();
    expect(api.generateLessonExercises.mock.calls.map((c) => c[0])).toEqual(["a", "d"]);
    expect(api.updateLessonContent.mock.calls.map((c) => c[0])).toEqual(["a", "d"]);
  });

  it("starts one run when the button is clicked twice", async () => {
    api.generateLessonExercises.mockImplementation(async (id: string) => drafts(id));
    mount();
    const button = await bulkButton();
    fireEvent.click(button);
    fireEvent.click(button);
    fireEvent.click(await screen.findByRole("button", { name: "Generate and save" }));
    await screen.findByText(/Exercises generated for 3 lessons/);
    expect(api.generateLessonExercises).toHaveBeenCalledTimes(3);
    expect(screen.queryByRole("button", { name: "Generate and save" })).toBeNull();
  });

  it("stops spending AI quota once the page unmounts", async () => {
    let release: (v: unknown) => void = () => {};
    api.generateLessonExercises.mockImplementationOnce(() => new Promise((r) => { release = r; }));
    const view = mount();
    fireEvent.click(await bulkButton());
    fireEvent.click(await screen.findByRole("button", { name: "Generate and save" }));
    await screen.findByText(/1 \/ 3 — Alpha/);
    view.unmount();
    release(drafts("a"));
    await waitFor(() => expect(api.updateLessonContent).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 20));
    expect(api.generateLessonExercises).toHaveBeenCalledTimes(1);
  });

  it("hides the button when no lesson is empty", async () => {
    api.listLessonsAdmin.mockResolvedValue({ data: [lesson("b", "Beta", 3)] });
    mount();
    await screen.findByText("Beta");
    expect(screen.queryByRole("button", { name: /Generate for/ })).toBeNull();
  });
});

describe("editing from the standalone lessons page", () => {
  it("saves while the unit filter is on all units", async () => {
    api.updateLesson.mockResolvedValue({});
    mount();
    await screen.findByText("Beta");
    const row = screen.getAllByRole("row").find((r) => r.textContent?.includes("Beta")) as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByDisplayValue("Beta"), { target: { value: "Beta 2" } });
    fireEvent.submit(screen.getByDisplayValue("Beta 2").closest("form") as HTMLFormElement);

    await waitFor(() => expect(api.updateLesson).toHaveBeenCalledWith("b", expect.objectContaining({ title: "Beta 2" })));
  });
});

it("ignores old lessons and unit options when the selected course changes", async () => {
  let finishLessons!: (value: unknown) => void;
  let finishUnits!: (value: unknown) => void;
  api.listCoursesAdmin.mockResolvedValue({ data: { courses: [{ id: "c", title: "Course" }] } });
  api.listLessonsAdmin.mockImplementationOnce(() => new Promise((resolve) => { finishLessons = resolve; }));
  api.listUnitsAdmin.mockImplementationOnce(() => new Promise((resolve) => { finishUnits = resolve; }));
  api.listUnitsAdmin.mockResolvedValue({ data: [{ id: "u1", title: "Current unit", course_id: "c" }] });
  mount();
  fireEvent.change((await screen.findByRole("option", { name: "Course" })).closest("select")!, { target: { value: "c" } });
  await screen.findByText("Beta");
  await screen.findByRole("option", { name: "Current unit" });
  await act(async () => {
    finishLessons({ data: [lesson("old", "Old lesson", 0)] });
    finishUnits({ data: [{ id: "old", title: "Old unit" }] });
  });
  expect(screen.queryByText("Old lesson")).toBeNull();
  expect(screen.queryByText("Old unit")).toBeNull();
  expect(screen.getByText("Beta")).toBeTruthy();
});

it("keeps an explicit zero lesson position in a populated list", async () => {
  api.listUnitsAdmin.mockResolvedValue({ data: [{ id: "u1", title: "Unit one", course_id: "c" }] });
  mount();
  await screen.findByText("Beta");
  fireEvent.click(screen.getByRole("button", { name: /Create Lesson/ }));
  fireEvent.change(screen.getByLabelText("Unit *"), { target: { value: "u1" } });
  fireEvent.change(screen.getByLabelText("Title *"), { target: { value: "First" } });
  const order = screen.getByLabelText("Order") as HTMLInputElement;
  expect(order.value).toBe("4");
  fireEvent.change(order, { target: { value: "0" } });
  fireEvent.submit(order.form!);
  await waitFor(() => expect(api.createLesson).toHaveBeenCalledWith(expect.objectContaining({ order_index: 0, unit_id: "u1" })));
});
