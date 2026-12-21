// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { VocabularyPage } from "./VocabularyPage";

const api = vi.hoisted(() => ({
  listVocabulary: vi.fn(),
  createVocabulary: vi.fn(),
  updateVocabulary: vi.fn(),
  deleteVocabulary: vi.fn(),
  bulkImportVocabulary: vi.fn(),
}));
vi.mock("../lib/adminApi", () => ({ ...api }));

const word = (n: number) => ({
  id: `w${n}`, word: `word${n}`, definition: `def ${n}`, translation: { vi: `vi${n}` },
  part_of_speech: "noun", pronunciation: "", difficulty_level: "A1",
});

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  Object.values(api).forEach((fn) => fn.mockReset());
  api.listVocabulary.mockResolvedValue({ success: true, data: [word(1), word(2)], total: 130 });
  api.createVocabulary.mockResolvedValue({ success: true });
});
afterEach(cleanup);

const mount = () =>
  render(
    <I18nProvider>
      <ConfirmProvider>
        <VocabularyPage />
      </ConfirmProvider>
    </I18nProvider>,
  );

describe("VocabularyPage", () => {
  it("uses the shared CEFR color families for vocabulary levels", async () => {
    const families = { A1: "a", A2: "a", B1: "b", B2: "b", C1: "c", C2: "c" };
    const levels = Object.entries(families);
    api.listVocabulary.mockResolvedValue({
      success: true,
      data: levels.map(([level], index) => ({ ...word(index + 1), difficulty_level: level })),
      total: levels.length,
    });

    mount();
    const table = within(await screen.findByRole("table"));
    for (const [level, family] of levels) {
      expect(table.getByText(level).classList.contains(`cefr-${family}`)).toBe(true);
    }
  });

  it("shows the server total and pages through the whole list", async () => {
    mount();
    await screen.findByText("word1");
    expect(api.listVocabulary).toHaveBeenLastCalledWith({ limit: 50, offset: 0, search: "", level: "" });
    expect(screen.getByText(/^130 /)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "3" }));
    await waitFor(() =>
      expect(api.listVocabulary).toHaveBeenLastCalledWith({ limit: 50, offset: 100, search: "", level: "" }),
    );
  });

  it("sends the level filter to the server and returns to page 1", async () => {
    mount();
    await screen.findByText("word1");
    fireEvent.click(screen.getByRole("button", { name: "2" }));
    await waitFor(() => expect(api.listVocabulary).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 50 })));
    fireEvent.click(screen.getByRole("button", { name: "B1" }));
    await waitFor(() =>
      expect(api.listVocabulary).toHaveBeenLastCalledWith({ limit: 50, offset: 0, search: "", level: "B1" }),
    );
  });

  it("debounces the search and sends it to the server", async () => {
    mount();
    await screen.findByText("word1");
    api.listVocabulary.mockClear();
    vi.useFakeTimers();
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "ap" } });
    fireEvent.change(box, { target: { value: "app" } });
    await act(async () => { vi.advanceTimersByTime(100); });
    expect(api.listVocabulary).not.toHaveBeenCalled();
    await act(async () => { vi.advanceTimersByTime(400); });
    vi.useRealTimers();
    await waitFor(() => expect(api.listVocabulary).toHaveBeenCalledTimes(1));
    expect(api.listVocabulary).toHaveBeenLastCalledWith({ limit: 50, offset: 0, search: "app", level: "" });
  });

  it("creates a word with no Vietnamese translation", async () => {
    mount();
    await screen.findByText("word1");
    fireEvent.click(screen.getByRole("button", { name: "+ Add Word" }));
    const dialog = await screen.findByRole("dialog");
    const [wordInput] = dialog.querySelectorAll("input");
    fireEvent.change(wordInput, { target: { value: "bare" } });
    fireEvent.change(dialog.querySelector("textarea")!, { target: { value: "a definition" } });
    fireEvent.submit(dialog.querySelector("form")!);
    await waitFor(() => expect(api.createVocabulary).toHaveBeenCalledTimes(1));
    expect(api.createVocabulary.mock.calls[0][0]).toMatchObject({ word: "bare", translation: "" });
  });

  it("filters vocabulary by part of speech and added date range", async () => {
    mount();
    await screen.findByText("word1");

    fireEvent.change(screen.getByLabelText("Part of speech"), { target: { value: "verb" } });
    await waitFor(() =>
      expect(api.listVocabulary).toHaveBeenLastCalledWith({
        limit: 50,
        offset: 0,
        search: "",
        level: "",
        part_of_speech: "verb",
      }),
    );

    fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-04-01" } });
    await waitFor(() =>
      expect(api.listVocabulary).toHaveBeenLastCalledWith({
        limit: 50,
        offset: 0,
        search: "",
        level: "",
        part_of_speech: "verb",
        date_from: "2026-04-01",
      }),
    );
  });
});
