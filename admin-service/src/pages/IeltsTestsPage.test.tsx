// @vitest-environment jsdom
// Deleting a paper cascades to every learner's attempt on it, so one click must not do it.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { ApiError } from "../lib/api";
import * as page from "./IeltsTestsPage";

const api = vi.hoisted(() => ({
  createIeltsTest: vi.fn(), deleteIeltsTest: vi.fn(), getIeltsTest: vi.fn(), listIeltsAttempts: vi.fn(),
  listIeltsTests: vi.fn(), updateIeltsTest: vi.fn(), uploadIeltsAudio: vi.fn(), validateIeltsTest: vi.fn(),
}));
vi.mock("../lib/adminApi", () => api);

const IeltsTestsPage = (page as any).IeltsTestsPage ?? (page as any).default;

describe("deleting an IELTS test", () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  const paper = (attempts: number) => ({
    data: [{ id: "t1", title: "Mock 1", test_type: "academic", skill_scope: "full", question_count: 3, attempt_count: attempts, is_published: true }],
  });
  const mount = () =>
    render(<I18nProvider><ConfirmProvider><IeltsTestsPage /></ConfirmProvider></I18nProvider>);

  it("asks first, naming the paper", async () => {
    api.listIeltsTests.mockResolvedValue(paper(0));
    api.deleteIeltsTest.mockResolvedValue({});
    mount();

    fireEvent.click(await screen.findByRole("button", { name: "Delete Mock 1" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("Mock 1");
    expect(api.deleteIeltsTest).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api.deleteIeltsTest).toHaveBeenCalledWith("t1"));
  });

  it("does not offer to delete a paper learners have sat", async () => {
    api.listIeltsTests.mockResolvedValue(paper(12));
    mount();

    const button = (await screen.findByRole("button", { name: "Delete Mock 1" })) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.title).toContain("12");
  });

  it("uploads listening audio via button and inserts URL into listening JSON", async () => {
    api.listIeltsTests.mockResolvedValue({ data: [] });
    api.uploadIeltsAudio.mockResolvedValue({
      data: { url: "/media/ielts/sample.mp3", size_bytes: 1234 },
    });
    mount();

    const uploadBtn = await screen.findByRole("button", { name: /upload listening audio/i });
    const fileInput = screen.getByLabelText("Listening audio file") as HTMLInputElement;
    const clickSpy = vi.spyOn(fileInput, "click");
    fireEvent.click(uploadBtn);
    expect(clickSpy).toHaveBeenCalled();

    const file = new File(["audio"], "sample.mp3", { type: "audio/mpeg" });
    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => expect(api.uploadIeltsAudio).toHaveBeenCalledWith(file));
    expect(await screen.findByText("/media/ielts/sample.mp3")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Insert into Listening" }));
    const textarea = screen.getByLabelText("Paper content (JSON)") as HTMLTextAreaElement;
    expect(textarea.value).toContain('"/media/ielts/sample.mp3"');
  });

  it("preserves publish error when validation runs after publish failure", async () => {
    api.listIeltsTests.mockResolvedValue({
      data: [{ id: "t1", title: "Mock 1", test_type: "academic", skill_scope: "full", question_count: 1, attempt_count: 0, is_published: false }],
    });
    api.getIeltsTest.mockResolvedValue({
      data: {
        id: "t1",
        title: "Mock 1",
        test_type: "academic",
        skill_scope: "full",
        question_count: 1,
        attempt_count: 0,
        is_published: false,
        content: { sections: [] },
      },
    });
    api.listIeltsAttempts.mockResolvedValue({ data: [] });
    api.updateIeltsTest.mockRejectedValue(new Error("Test cannot be published: missing audio"));
    api.validateIeltsTest.mockResolvedValue({
      data: { publishable: false, problems: ["Listening part 1 has no audio_url"], counts: {} },
    });
    mount();

    fireEvent.click(await screen.findByText("Mock 1"));
    await waitFor(() => expect(api.getIeltsTest).toHaveBeenCalledWith("t1"));

    fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    expect(await screen.findByText(/Test cannot be published: missing audio/)).toBeTruthy();
    expect(await screen.findByText("Listening part 1 has no audio_url")).toBeTruthy();
  });
});

describe("the IELTS list past the first page", () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  it("asks for the next offset", async () => {
    api.listIeltsTests.mockResolvedValue({
      data: Array.from({ length: 101 }, (_, i) => ({ id: `t${i}`, title: `Mock ${i}`, test_type: "academic", skill_scope: "full", question_count: 1, attempt_count: 0, is_published: false })),
    });
    render(<I18nProvider><ConfirmProvider><IeltsTestsPage /></ConfirmProvider></I18nProvider>);
    await screen.findByText("Mock 0");
    expect(screen.queryByText("Mock 100")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(api.listIeltsTests).toHaveBeenCalledWith({ limit: 101, offset: 100 }));
  });
});

describe("the paper in the editor is the paper that is saved", () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  const row = (id: string) => ({
    id, title: `Mock ${id}`, test_type: "academic", skill_scope: "full", question_count: 1, attempt_count: 0, is_published: false,
  });
  const detail = (id: string) => ({ data: { ...row(id), content: { sections: [], from: id }, content_hash: `hash-${id}` } });
  const mount = async () => {
    api.listIeltsTests.mockResolvedValue({ data: [row("a"), row("b")] });
    api.listIeltsAttempts.mockResolvedValue({ data: [] });
    render(<I18nProvider><ConfirmProvider><IeltsTestsPage /></ConfirmProvider></I18nProvider>);
    await screen.findByText("Mock a");
  };
  const title = () => screen.queryByLabelText("Title") as HTMLInputElement | null;

  it("offers no save while a paper is loading or after it failed, and can retry", async () => {
    api.getIeltsTest.mockResolvedValueOnce(detail("a")).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(detail("b"));
    await mount();
    fireEvent.click(screen.getByText("Mock a"));
    await waitFor(() => expect(title()?.value).toBe("Mock a"));

    fireEvent.click(screen.getByText("Mock b"));
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    expect((await screen.findByRole("alert")).textContent).toContain("offline");
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(title()?.value).toBe("Mock b"));
    expect(api.updateIeltsTest).not.toHaveBeenCalled();
  });

  it("ignores an answer for a paper that is no longer selected", async () => {
    let answerA: (v: unknown) => void = () => {};
    api.getIeltsTest.mockImplementation((id: string) =>
      id === "a" ? new Promise((r) => { answerA = r; }) : Promise.resolve(detail("b")));
    api.updateIeltsTest.mockResolvedValue({ data: { ...detail("b").data, content_hash: "hash-b2" } });
    await mount();
    fireEvent.click(screen.getByText("Mock a"));
    fireEvent.click(screen.getByText("Mock b"));
    await waitFor(() => expect(title()?.value).toBe("Mock b"));
    await act(async () => { answerA(detail("a")); });

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateIeltsTest).toHaveBeenCalledTimes(1));
    expect(api.updateIeltsTest).toHaveBeenLastCalledWith(
      "b", expect.objectContaining({ title: "Mock b", content: { sections: [], from: "b" } }), "hash-b");

    // The next save is compared with what the server stored.
    await screen.findByText("Saved");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateIeltsTest).toHaveBeenCalledTimes(2));
    expect(api.updateIeltsTest.mock.calls[1][2]).toBe("hash-b2");
  });

  it("a save that ends after another paper was opened leaves that paper alone", async () => {
    let finish: (v: unknown) => void = () => {};
    api.getIeltsTest.mockImplementation(async (id: string) => detail(id));
    api.updateIeltsTest.mockReturnValueOnce(new Promise((r) => { finish = r; })).mockResolvedValue(detail("b"));
    await mount();
    fireEvent.click(screen.getByText("Mock a"));
    await waitFor(() => expect(title()?.value).toBe("Mock a"));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    fireEvent.click(screen.getByText("Mock b"));
    await waitFor(() => expect(title()?.value).toBe("Mock b"));
    await act(async () => { finish(detail("a")); });

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateIeltsTest).toHaveBeenCalledTimes(2));
    expect(api.updateIeltsTest.mock.calls[1].slice(0, 3)).toEqual(["b", expect.objectContaining({ title: "Mock b" }), "hash-b"]);
  });

  it("explains a refused stale save and keeps the edits", async () => {
    api.getIeltsTest.mockResolvedValue(detail("a"));
    api.updateIeltsTest.mockRejectedValue(
      new ApiError("raw", 409, { error: { details: { reason: "ielts_test_changed" } } }));
    await mount();
    fireEvent.click(screen.getByText("Mock a"));
    await waitFor(() => expect(title()?.value).toBe("Mock a"));
    fireEvent.change(title()!, { target: { value: "My edit" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Someone else changed this paper/)).toBeTruthy();
    expect(title()!.value).toBe("My edit");
  });
});
