// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { CourseImportModal } from "./CourseImportModal";
import { I18nProvider } from "../lib/i18n";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const mount = (locale: "en" | "vi") => {
  const store = new Map<string, string>([["lexi_admin_locale", locale]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  render(<I18nProvider><MemoryRouter><CourseImportModal onImported={vi.fn()} onClose={vi.fn()} /></MemoryRouter></I18nProvider>);
};

it("loads a sample in the admin's language that the text parser reads in full", () => {
  mount("en");
  fireEvent.click(screen.getByText("Show sample"));
  const text = (screen.getByRole("textbox") as HTMLTextAreaElement).value;
  expect(text).toContain("Description:");
  expect(text).not.toContain("Mô tả");
  fireEvent.click(screen.getByText("Parse data"));
  expect(screen.getByText("Preview (1 courses)")).toBeTruthy();
  expect(screen.getByText("(A2 · en)")).toBeTruthy();
  expect(screen.getAllByText(/— 2 lessons/)).toHaveLength(2);
});

it("keeps the Vietnamese sample for a Vietnamese admin", () => {
  mount("vi");
  fireEvent.click(screen.getByText("Xem mẫu"));
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toContain("Mô tả:");
  fireEvent.click(screen.getByText("Phân tích dữ liệu"));
  expect(screen.getByText("Xem trước (1 khóa học)")).toBeTruthy();
});
