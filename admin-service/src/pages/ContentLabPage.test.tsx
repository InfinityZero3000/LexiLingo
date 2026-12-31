// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { ContentLabPage } from "./ContentLabPage";

const api = vi.hoisted(() => ({
  bulkImportGrammar: vi.fn(),
  bulkImportQuestions: vi.fn(),
  bulkImportTestExams: vi.fn(),
  createGrammar: vi.fn(),
  createQuestion: vi.fn(),
  createTestExam: vi.fn(),
  deleteGrammar: vi.fn(),
  deleteQuestion: vi.fn(),
  deleteTestExam: vi.fn(),
  listGrammar: vi.fn(),
  listQuestions: vi.fn(),
  listTestExams: vi.fn(),
  updateGrammar: vi.fn(),
  updateQuestion: vi.fn(),
  updateTestExam: vi.fn(),
}));
vi.mock("../lib/adminApi", () => ({ ...api }));

const question = (over = {}) => ({
  id: "q1", prompt: "Pick the noun", question_type: "mcq", options: ["run", "table", "quickly"],
  answer: "table", explanation: null, difficulty_level: "A1", tags: ["nouns"], is_active: true, ...over,
});
const exam = (over = {}) => ({
  id: "e1", title: "Placement", description: null, level: "A1", duration_minutes: 20, passing_score: 70,
  question_ids: ["q1"], is_published: false, ...over,
});

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  Object.values(api).forEach((fn) => fn.mockReset());
  api.listGrammar.mockResolvedValue({ data: [] });
  api.listQuestions.mockResolvedValue({ data: [question()] });
  api.listTestExams.mockResolvedValue({ data: [exam()] });
  api.createQuestion.mockResolvedValue({ success: true });
  api.updateQuestion.mockResolvedValue({ success: true });
  api.createTestExam.mockResolvedValue({ success: true });
  api.updateTestExam.mockResolvedValue({ success: true });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const mount = () =>
  render(
    <I18nProvider>
      <ConfirmProvider>
        <ContentLabPage />
      </ConfirmProvider>
    </I18nProvider>,
  );

const openTab = async (name: string) => {
  fireEvent.click(await screen.findByRole("tab", { name }));
};
const rowOf = async (text: string) => {
  await screen.findByText(text);
  return screen.getAllByRole("row").find((r) => r.textContent?.includes(text)) as HTMLElement;
};

describe("question form", () => {
  it("creates an mcq with options array and the selected option text as answer", async () => {
    mount();
    await openTab("Question Bank");
    fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "Capital of France?" } });
    fireEvent.change(screen.getByLabelText("Option 1"), { target: { value: " Paris " } });
    fireEvent.change(screen.getByLabelText("Option 2"), { target: { value: "Rome" } });
    fireEvent.click(screen.getByRole("button", { name: "+ Add option" }));
    fireEvent.click(screen.getByLabelText("Mark option 1 as the correct answer"));
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createQuestion).toHaveBeenCalledTimes(1));
    expect(api.createQuestion.mock.calls[0][0]).toMatchObject({
      prompt: "Capital of France?",
      question_type: "mcq",
      options: ["Paris", "Rome"],
      answer: "Paris",
      tags: [],
    });
  });

  it("blocks save and shows errors when no option is marked correct", async () => {
    mount();
    await openTab("Question Bank");
    fireEvent.change(screen.getByLabelText("Option 1"), { target: { value: "a" } });
    fireEvent.change(screen.getByLabelText("Option 2"), { target: { value: "A " } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText(/same once extra spaces/)).toBeTruthy();
    expect(screen.getByText("Mark exactly one option as correct.")).toBeTruthy();
    expect(api.createQuestion).not.toHaveBeenCalled();
  });

  it("loads an existing question with its options and correct radio, tags as chips", async () => {
    mount();
    await openTab("Question Bank");
    fireEvent.click(within(await rowOf("Pick the noun")).getByRole("button", { name: "Edit" }));
    expect((screen.getByLabelText("Option 2") as HTMLInputElement).value).toBe("table");
    expect((screen.getByLabelText("Mark option 2 as the correct answer") as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText("Mark option 1 as the correct answer") as HTMLInputElement).checked).toBe(false);
    expect(screen.getByRole("button", { name: "Remove tag nouns" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Update" }));
    await waitFor(() => expect(api.updateQuestion).toHaveBeenCalled());
    expect(api.updateQuestion.mock.calls[0][1]).toMatchObject({ answer: "table", options: ["run", "table", "quickly"], tags: ["nouns"] });
  });

  it("maps a legacy index answer and warns when the stored answer matches nothing", async () => {
    api.listQuestions.mockResolvedValue({
      data: [question({ answer: 0 }), question({ id: "q2", prompt: "Broken one", answer: "missing" })],
    });
    mount();
    await openTab("Question Bank");
    fireEvent.click(within(await rowOf("Pick the noun")).getByRole("button", { name: "Edit" }));
    expect((screen.getByLabelText("Mark option 1 as the correct answer") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(await rowOf("Broken one")).getByRole("button", { name: "Edit" }));
    expect((await screen.findByRole("alert")).textContent).toContain("does not match any option");
  });

  it("uses a plain answer input for fill_blank", async () => {
    mount();
    await openTab("Question Bank");
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "fill_blank" } });
    fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "She ___ home." } });
    fireEvent.change(screen.getByLabelText("Answer"), { target: { value: "went" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createQuestion).toHaveBeenCalled());
    expect(api.createQuestion.mock.calls[0][0]).toMatchObject({ question_type: "fill_blank", answer: "went", options: null });
  });
});

describe("test exam picker", () => {
  const pool = ["a", "b", "c", "d", "e"].map((x) => question({ id: `id-${x}`, prompt: `Question ${x}` }));

  const openPicker = async () => {
    api.listQuestions.mockResolvedValue({ data: pool });
    mount();
    await openTab("Test Exams");
    await screen.findByLabelText(/Question a/);
  };

  it("requests the filtered list at the exam level with limit 200", async () => {
    await openPicker();
    expect(api.listQuestions).toHaveBeenCalledWith({ level: "A1", q: undefined, limit: 200 });
  });

  it("sends the ticked questions in selection order as an array", async () => {
    await openPicker();
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Quiz" } });
    fireEvent.click(screen.getByLabelText(/Question c/));
    fireEvent.click(screen.getByLabelText(/Question a/));
    expect(screen.getByText("Selected (2)")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createTestExam).toHaveBeenCalled());
    expect(api.createTestExam.mock.calls[0][0].question_ids).toEqual(["id-c", "id-a"]);
  });

  it("removes a selected question with its × button", async () => {
    await openPicker();
    fireEvent.click(screen.getByLabelText(/Question b/));
    fireEvent.click(screen.getByRole("button", { name: "Remove selected question 1" }));
    expect(screen.getByText("Selected (0)")).toBeTruthy();
  });

  it("random pick adds N distinct questions that are not already selected", async () => {
    vi.spyOn(Math, "random").mockReturnValue(0.5);
    await openPicker();
    fireEvent.click(screen.getByLabelText(/Question a/));
    fireEvent.change(screen.getByLabelText("How many"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Pick 3 random" }));
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createTestExam).toHaveBeenCalled());
    const ids: string[] = api.createTestExam.mock.calls[0][0].question_ids;
    expect(ids).toHaveLength(4);
    expect(new Set(ids).size).toBe(4);
    expect(ids[0]).toBe("id-a");
  });

  it("random pick takes everything left and reports how many were added", async () => {
    await openPicker();
    for (const x of ["a", "b", "c"]) fireEvent.click(screen.getByLabelText(new RegExp(`Question ${x}`)));
    fireEvent.change(screen.getByLabelText("How many"), { target: { value: "9" } });
    fireEvent.click(screen.getByRole("button", { name: "Pick 9 random" }));
    expect(screen.getByText("Selected (5)")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain("Added 2 of 9");
  });

  it("flags ungradable questions, excludes them from random pick and warns under 5 gradable", async () => {
    const mixed = [
      question({ id: "g1", prompt: "Good one" }),
      question({ id: "g2", prompt: "Good two" }),
      question({ id: "off", prompt: "Switched off", is_active: false }),
      question({ id: "fb", prompt: "Fill it", question_type: "fill_blank", options: null }),
    ];
    api.listQuestions.mockResolvedValue({ data: mixed });
    mount();
    await openTab("Test Exams");
    await screen.findByLabelText(/Good one/);
    expect(screen.getAllByText("Not used by the exam")).toHaveLength(2);
    expect(within(screen.getByLabelText(/Switched off/).closest("label") as HTMLElement).getByText("Not used by the exam")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("How many"), { target: { value: "9" } });
    fireEvent.click(screen.getByRole("button", { name: "Pick 9 random" }));
    expect(screen.getByText("Selected (2)")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain("Added 2 of 9");
    expect(screen.getByRole("alert").textContent).toContain("fewer than 5 selected questions are gradable");
  });

  it("loads an existing exam's question ids, showing known prompts", async () => {
    mount();
    await openTab("Test Exams");
    fireEvent.click(within(await rowOf("Placement")).getByRole("button", { name: "Edit" }));
    expect(screen.getByText("Selected (1)")).toBeTruthy();
    const selected = screen.getByRole("list");
    expect(within(selected).getByText("Pick the noun")).toBeTruthy();
  });
});

describe("clearing optional fields", () => {
  it("sends null for a cleared exam description", async () => {
    api.listTestExams.mockResolvedValue({ data: [exam({ description: "Old text" })] });
    mount();
    await openTab("Test Exams");
    fireEvent.click(within(await rowOf("Placement")).getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByDisplayValue("Old text"), { target: { value: "" } });
    fireEvent.submit(screen.getByDisplayValue("Placement").closest("form") as HTMLFormElement);
    await waitFor(() => expect(api.updateTestExam).toHaveBeenCalled());
    expect(api.updateTestExam.mock.calls[0][1]).toMatchObject({ description: null });
  });
});

describe("content lists past the first page", () => {
  const many = Array.from({ length: 101 }, (_, i) => question({ id: `q${i}`, prompt: `Item ${i}` }));
  const firstPage = { limit: 101, offset: 0 };

  it("asks for the next offset and resets to the first page when a filter changes", async () => {
    api.listQuestions.mockResolvedValue({ data: many });
    mount();
    await openTab("Question Bank");
    await screen.findByText("Item 0");
    expect(screen.queryByText("Item 100")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(api.listQuestions).toHaveBeenCalledWith(expect.objectContaining({ limit: 101, offset: 100 })));

    fireEvent.change(screen.getByLabelText("Filter question type"), { target: { value: "mcq" } });
    await waitFor(() =>
      expect(api.listQuestions).toHaveBeenCalledWith({ ...firstPage, question_type: "mcq", q: undefined, level: undefined }),
    );
    expect(api.listQuestions).not.toHaveBeenCalledWith(expect.objectContaining({ offset: 100, question_type: "mcq" }));
  });

  it("sends the typed search to the server", async () => {
    mount();
    await openTab("Question Bank");
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "noun" } });
    await waitFor(() => expect(api.listQuestions).toHaveBeenCalledWith(expect.objectContaining({ q: "noun", offset: 0 })));
  });

  it("pages grammar and test exams by offset", async () => {
    api.listGrammar.mockResolvedValue({
      data: Array.from({ length: 101 }, (_, i) => ({ id: `g${i}`, title: `Rule ${i}`, level: "A1", content: "", is_active: true })),
    });
    api.listTestExams.mockResolvedValue({ data: Array.from({ length: 101 }, (_, i) => exam({ id: `e${i}`, title: `Exam ${i}` })) });
    mount();
    await screen.findByText("Rule 0");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(api.listGrammar).toHaveBeenCalledWith({ limit: 101, offset: 100 }));
    await openTab("Test Exams");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(api.listTestExams).toHaveBeenCalledWith({ limit: 101, offset: 100 }));
  });

  it("publishes a grammar draft with its examples and shows why the server refused", async () => {
    api.listGrammar.mockResolvedValue({
      data: [{ id: "g1", title: "Present simple", level: "A1", content: "Use it for habits.", summary_vi: "Thói quen.", examples: ["I work."], is_active: true, is_published: false }],
    });
    api.updateGrammar.mockRejectedValue(new Error("This lesson cannot be published yet: add a summary."));
    mount();
    await screen.findByText("Draft");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Examples (one per line)"), { target: { value: "I work.\n\n She works. " } });
    fireEvent.click(screen.getByLabelText("Show this lesson to learners"));
    fireEvent.click(screen.getByRole("button", { name: "Update" }));
    await waitFor(() =>
      expect(api.updateGrammar).toHaveBeenCalledWith("g1", expect.objectContaining({ examples: ["I work.", "She works."], summary_vi: "Thói quen.", is_published: true })),
    );
    await screen.findByText(/add a summary/);
  });
});
