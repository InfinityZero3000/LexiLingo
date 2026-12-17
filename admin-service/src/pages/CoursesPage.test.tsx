// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { CoursesPage } from "./CoursesPage";

const api = vi.hoisted(() => ({ listCoursesAdmin: vi.fn(), listOpenCourses: vi.fn(), importOpenCourse: vi.fn() }));
vi.mock("../lib/adminApi", async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock("../lib/categoriesApi", () => ({ listCategories: vi.fn().mockResolvedValue([]) }));
vi.mock("../lib/contentAgentApi", async (orig) => ({
  ...(await orig<object>()),
  listContentAgentJobs: vi.fn().mockResolvedValue({ jobs: [] }),
}));
const perms = vi.hoisted(() => ({ allowed: true }));
vi.mock("../lib/usePermissions", () => ({ usePermissions: () => ({ can: () => perms.allowed }) }));

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  perms.allowed = true;
  api.listCoursesAdmin.mockReset();
  api.listCoursesAdmin.mockResolvedValue({ data: { courses: [], total: 0, page: 1, page_size: 20, total_pages: 1 } });
});
afterEach(cleanup);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <ConfirmProvider>
          <MemoryRouter>
            <CoursesPage />
          </MemoryRouter>
        </ConfirmProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );

describe("CoursesPage search", () => {
  it("submits the typed search to the server on the first request after Enter", async () => {
    mount();
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByPlaceholderText(/search/i), { target: { value: "ielts" } });
    expect(api.listCoursesAdmin).toHaveBeenCalledTimes(1);
    fireEvent.submit(screen.getByPlaceholderText(/search/i).closest("form")!);
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalledTimes(2));
    expect(api.listCoursesAdmin).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, search: "ielts" }));
  });

  it("Clear filters reloads when only the search was set", async () => {
    mount();
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalledTimes(1));
    const box = screen.getByPlaceholderText(/search/i);
    fireEvent.change(box, { target: { value: "ielts" } });
    fireEvent.submit(box.closest("form")!);
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("button", { name: /clear filters/i }));
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalledTimes(3));
    expect(api.listCoursesAdmin).toHaveBeenLastCalledWith(expect.objectContaining({ search: undefined }));
  });

  it("sends date_from and date_to filters to the server", async () => {
    mount();
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-01-15" } });
    await waitFor(() =>
      expect(api.listCoursesAdmin).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 1, date_from: "2026-01-15" }),
      ),
    );
  });
});

describe("CoursesPage agent launcher", () => {
  it("is hidden without content_agent:create", async () => {
    perms.allowed = false;
    mount();
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalled());
    expect(document.querySelector(".content-agent-launch-button")).toBeNull();
  });

  it("is shown with it", async () => {
    mount();
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalled());
    expect(document.querySelector(".content-agent-launch-button")).not.toBeNull();
  });
  it("is not offered inside the create-course form without it", async () => {
    perms.allowed = false;
    mount();
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalled());
    fireEvent.click(screen.getAllByRole("button", { name: /create course/i })[0]);
    await waitFor(() => expect(document.querySelector("dialog, [role='dialog']")).not.toBeNull());
    expect(document.querySelector(".form-agent-callout")).toBeNull();
    expect(document.querySelector(".content-agent-launch-button")).toBeNull();
  });

  it("is offered inside the create-course form with it", async () => {
    mount();
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalled());
    fireEvent.click(screen.getAllByRole("button", { name: /create course/i })[0]);
    await waitFor(() => expect(document.querySelector(".form-agent-callout")).not.toBeNull());
  });
});

describe("Open course library", () => {
  it("hides import from read-only admins", async () => {
    perms.allowed = false;
    mount();
    await waitFor(() => expect(api.listCoursesAdmin).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Import Data" })).toBeNull();
  });

  it("previews answers before writing and opens the new draft instead of duplicating it", async () => {
    api.listOpenCourses.mockResolvedValue([{
      key: "verbs", title: "Verbs", level: "A2", credit: "Author", license: "MIT",
      source: "https://example.org", imported_id: null,
      units: [{ title: "Past simple", lessons: [{ title: "Past 1", exercises: [
        { question: "I {blank} home.", correct_answer: "went" },
      ] }] }],
    }]);
    api.importOpenCourse.mockResolvedValue("draft-id");
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Import Data" }));
    fireEvent.click(screen.getByText("Học liệu mở"));
    fireEvent.click(await screen.findByText(/Past 1/));
    expect(screen.getByText("went")).toBeTruthy();
    expect(api.importOpenCourse).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Nhập dưới dạng nháp"));
    const link = await screen.findByText("Mở danh sách chương");
    expect(link.getAttribute("href")).toBe("/admin/courses/draft-id/units");
    expect(api.importOpenCourse).toHaveBeenCalledWith("verbs");
    expect(screen.queryByText("Nhập dưới dạng nháp")).toBeNull();
    expect(api.listCoursesAdmin).toHaveBeenCalledTimes(2);
  });
});

it("keeps B2 results when the A1 request finishes late", async () => {
  let finish!: (value: unknown) => void;
  const rows = (level: string) => ({ data: { courses: [{ id: level, title: level + " course", level }], total: 1 } });
  api.listCoursesAdmin.mockImplementation(({ level }) =>
    level === "A1" ? new Promise((resolve) => { finish = resolve; }) : Promise.resolve(rows(level)),
  );
  mount();
  const filter = screen.getByRole("option", { name: "A1" }).closest("select")!;
  fireEvent.change(filter, { target: { value: "A1" } });
  fireEvent.change(filter, { target: { value: "B2" } });
  await screen.findByText("B2 course");
  await act(async () => finish(rows("A1")));
  expect(screen.queryByText("A1 course")).toBeNull();
  expect(screen.getByText("B2 course")).toBeTruthy();
});
