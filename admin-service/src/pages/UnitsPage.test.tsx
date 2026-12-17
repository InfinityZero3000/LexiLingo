// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { UnitsPage } from "./UnitsPage";

const api = vi.hoisted(() => ({
  listUnitsAdmin: vi.fn(), listCoursesAdmin: vi.fn(), createUnit: vi.fn(), updateUnit: vi.fn(), deleteUnit: vi.fn(),
  courseImageUploader: vi.fn(() => vi.fn()),
}));
vi.mock("../lib/adminApi", () => api);

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <ConfirmProvider><MemoryRouter><UnitsPage /></MemoryRouter></ConfirmProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );

describe("standalone units page", () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  it("saves an edit while the course filter is on all courses", async () => {
    api.listCoursesAdmin.mockResolvedValue({ data: { courses: [] } });
    api.listUnitsAdmin.mockResolvedValue({ data: [{ id: "u1", course_id: "c1", title: "Old unit", description: "", order_index: 1, total_lessons: 0 }] });
    api.updateUnit.mockResolvedValue({});

    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByDisplayValue("Old unit"), { target: { value: "New unit" } });
    fireEvent.submit(screen.getByDisplayValue("New unit").closest("form") as HTMLFormElement);

    await waitFor(() => expect(api.updateUnit).toHaveBeenCalledWith("u1", expect.objectContaining({ title: "New unit" })));
  });

  it("keeps an explicit zero unit position in a populated list", async () => {
    api.listCoursesAdmin.mockResolvedValue({ data: { courses: [{ id: "c", title: "Course" }] } });
    api.listUnitsAdmin.mockResolvedValue({ data: [{ id: "u", title: "Existing", course_id: "c", order_index: 0 }] });
    mount();
    await screen.findByText("Existing");
    fireEvent.click(screen.getByRole("button", { name: /Create Unit/ }));
    fireEvent.change(screen.getByLabelText("Course *"), { target: { value: "c" } });
    fireEvent.change(screen.getByLabelText("Title *"), { target: { value: "First" } });
    const order = screen.getByLabelText("Order") as HTMLInputElement;
    expect(order.value).toBe("1");
    fireEvent.change(order, { target: { value: "0" } });
    fireEvent.submit(order.form!);
    await waitFor(() => expect(api.createUnit).toHaveBeenCalledWith(expect.objectContaining({ order_index: 0, course_id: "c" })));
  });

  it("ignores errors from previous searches", async () => {
    let reject!: (err: Error) => void;
    api.listCoursesAdmin.mockResolvedValue({ data: { courses: [] } });
    api.listUnitsAdmin.mockImplementationOnce(() => new Promise((_, fail) => { reject = fail; }));
    api.listUnitsAdmin.mockResolvedValue({ data: [{ id: "u", title: "Current row", course_id: "c", order_index: 0 }] });
    mount();
    const search = screen.getByPlaceholderText("Search units...");
    fireEvent.change(search, { target: { value: "Current" } });
    fireEvent.submit(search.closest("form")!);
    await screen.findByText("Current row");
    await act(async () => reject(new Error("old request")));
    expect(screen.queryByText("old request")).toBeNull();
    expect(screen.getByText("Current row")).toBeTruthy();
  });
});
