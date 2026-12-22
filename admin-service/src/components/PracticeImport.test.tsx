// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { CourseImportModal } from "./CourseImportModal";
import { I18nProvider } from "../lib/i18n";
import * as api from "../lib/practiceApi";

vi.mock("../lib/practiceApi", () => ({
  parsePractice: vi.fn(), checkPractice: vi.fn(), savePractice: vi.fn(),
}));
// Rendered in Vietnamese: the strings below are the vi copy, checked word for word.
beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "vi"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

async function mount() {
  const imported = vi.fn();
  render(<I18nProvider><MemoryRouter><CourseImportModal onImported={imported} onClose={vi.fn()} /></MemoryRouter></I18nProvider>);
  fireEvent.click(screen.getByText("Tệp bài tập"));
  vi.mocked(api.parsePractice).mockResolvedValue([{
    unit: "Unit", lesson: "Lesson", question: "I {blank} happy.", answer: "am",
    options: ["am","is"], explanation: "First person", reading: "",
  }]);
  fireEvent.change(screen.getByLabelText("Tệp bài tập"),
    { target: { files: [new File([""],"sample.csv")] } });
  fireEvent.change(await screen.findByLabelText("Tác giả"), { target: {value: "Tester"} });
  fireEvent.change(screen.getByLabelText(/Giấy phép hoặc/), {target:{value:"CC BY"}});
  return imported;
}

it("blocks wrong answers and requires explicit spelling and rights confirmation", async () => {
  const imported = await mount();
  vi.mocked(api.checkPractice).mockResolvedValue({
    errors: [], warnings: [{ row: 1, message: "Tên riêng" }], digest: "abc",
  });
  vi.mocked(api.savePractice).mockResolvedValue({ id: "course" });
  fireEvent.click(screen.getByText("Kiểm tra 1 câu"));
  const input = await screen.findByLabelText(/Đáp án đối chiếu/);
  expect(screen.queryByLabelText("Đáp án gốc")).toBeNull();
  fireEvent.change(input, {target:{value:"is"}});
  expect(screen.getByRole("alert").textContent).toContain("Không khớp");
  fireEvent.change(input, {target:{value:"am"}});
  expect(screen.queryByText("Nhập bản nháp đã kiểm tra")).toBeNull();
  fireEvent.click(screen.getByLabelText(/Tên riêng/));
  const submit = screen.getByText("Nhập bản nháp đã kiểm tra");
  fireEvent.click(submit);
  expect(api.savePractice).not.toHaveBeenCalled();
  fireEvent.click(screen.getByLabelText(/Tôi đã rà soát/));
  fireEvent.click(submit);
  expect((await screen.findByRole("link")).getAttribute("href")).toBe("/admin/courses/course/units");
  expect(api.savePractice).toHaveBeenCalledWith(expect.anything(),"abc",["am"],[1],true);
  expect(imported).toHaveBeenCalledOnce();
});

it("keeps invalid imports editable and requires revalidation after correction", async () => {
  await mount();
  vi.mocked(api.checkPractice).mockResolvedValue({
    errors: [{row:1,message:"Sai lựa chọn"}], warnings: [], digest: "x",
  });
  fireEvent.click(screen.getByText("Kiểm tra 1 câu"));
  expect((await screen.findByRole("alert")).textContent).toContain("Sai lựa chọn");
  fireEvent.change(screen.getByLabelText("Đáp án gốc"),{target:{value:"are"}});
  expect(screen.queryByRole("alert")).toBeNull();
  expect(api.savePractice).not.toHaveBeenCalled();
});

it("preserves the check across tabs and rejects a misaligned batch key", async () => {
  await mount();
  vi.mocked(api.checkPractice).mockResolvedValue({errors: [], warnings: [], digest: "signed"});
  fireEvent.click(screen.getByText("Kiểm tra 1 câu"));
  await screen.findByLabelText(/Đáp án đối chiếu/);
  fireEvent.click(screen.getByText("CSV"));
  fireEvent.click(screen.getByText("Tệp bài tập"));
  fireEvent.click(screen.getByText(/Đối chiếu hàng loạt/));
  const batch = screen.getByLabelText(/Dán mỗi đáp án/);
  fireEvent.change(batch, {target:{value:"am\nis"}});
  fireEvent.click(screen.getByText("Đối chiếu cả tệp"));
  expect(screen.getByRole("alert").textContent).toContain("đúng 1 dòng");
  fireEvent.change(batch, {target:{value:"am"}});
  fireEvent.click(screen.getByText("Đối chiếu cả tệp"));
  expect(screen.getByText(/Khớp đáp án/)).toBeTruthy();
  expect(api.savePractice).not.toHaveBeenCalled();
});
