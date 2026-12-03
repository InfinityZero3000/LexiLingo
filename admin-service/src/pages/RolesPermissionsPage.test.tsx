// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { RolesPermissionsPage } from "./RolesPermissionsPage";

const api = vi.hoisted(() => ({
  getRoles: vi.fn(),
  getPermissions: vi.fn(),
  getRoleWithPermissions: vi.fn(),
  setRolePermissions: vi.fn(),
  createRole: vi.fn(),
  deleteRole: vi.fn(),
}));
vi.mock("../lib/rbacApi", () => ({ ...api }));
const auth = vi.hoisted(() => ({ role: "admin" }));
vi.mock("../components/AuthProvider", () => ({ useAuth: () => ({ role: auth.role }) }));

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  Object.values(api).forEach((fn) => fn.mockReset());
  auth.role = "admin";
});
afterEach(cleanup);

const role = (slug: string, level: number) => ({
  id: slug, name: slug, slug, description: "", level, is_system: true, is_active: true, created_at: "",
});
const permission = (slug: string, resource: string) => ({
  id: slug, name: slug, slug, resource, action: slug.split(":")[1], description: "", created_at: "",
});

const renderPage = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <I18nProvider>
        <ConfirmProvider>
          <RolesPermissionsPage />
        </ConfirmProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );

describe("RolesPermissionsPage", () => {
  it("shows which roles hold which permission, read-only for a plain admin", async () => {
    const users = permission("users:read", "users");
    const courses = permission("courses:write", "courses");
    api.getRoles.mockResolvedValue([role("admin", 1), role("user", 0)]);
    api.getPermissions.mockResolvedValue([users, courses]);
    api.getRoleWithPermissions.mockImplementation(async (slug: string) => ({
      ...role(slug, slug === "admin" ? 1 : 0),
      permissions: slug === "admin" ? [users, courses] : [users],
    }));

    renderPage();

    await waitFor(() => expect(screen.getByText("users:read")).toBeTruthy());
    expect(screen.getByRole("note").textContent).toMatch(/set by a super admin/);
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    // admin holds both permissions, user holds one
    expect(screen.getAllByLabelText("Granted")).toHaveLength(3);
    expect(screen.getAllByLabelText("Not granted")).toHaveLength(1);
    // columns are ordered by level, lowest first
    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(headers[1]).toContain("user");
    expect(headers[2]).toContain("admin");
  });

  it("explains an unseeded permission table", async () => {
    api.getRoles.mockResolvedValue([role("admin", 1)]);
    api.getPermissions.mockResolvedValue([]);
    api.getRoleWithPermissions.mockResolvedValue({ ...role("admin", 1), permissions: [] });

    renderPage();

    await waitFor(() => expect(screen.getByText("No permission data yet")).toBeTruthy());
  });

  it("surfaces a load failure", async () => {
    api.getRoles.mockRejectedValue(new Error("forbidden"));
    api.getPermissions.mockResolvedValue([]);

    renderPage();

    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("forbidden"));
  });

  it("lets a super admin untick an admin permission and saves the whole set", async () => {
    auth.role = "super_admin";
    const users = permission("users:read", "users");
    const courses = permission("courses:read", "courses");
    api.getRoles.mockResolvedValue([role("admin", 1), role("super_admin", 2)]);
    api.getPermissions.mockResolvedValue([users, courses]);
    api.getRoleWithPermissions.mockImplementation(async (slug: string) => ({
      ...role(slug, slug === "admin" ? 1 : 2),
      permissions: [users, courses],
    }));
    api.setRolePermissions.mockResolvedValue({});

    renderPage();
    const box = await screen.findByLabelText("admin: courses:read");
    expect((box as HTMLInputElement).checked).toBe(true);
    // only admin-level columns are editable
    expect(screen.queryByLabelText("super_admin: courses:read")).toBeNull();

    fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.setRolePermissions).toHaveBeenCalledWith("admin", ["users:read"]));
    expect(await screen.findByText("Permissions saved")).toBeTruthy();
  });

  it("reloads the roles after a partial save so the saved ones are not shown as pending", async () => {
    auth.role = "super_admin";
    const users = permission("users:read", "users");
    const roles = [role("admin", 1), role("editor", 1)];
    api.getRoles.mockResolvedValue(roles);
    api.getPermissions.mockResolvedValue([users]);
    api.getRoleWithPermissions.mockImplementation(async (slug: string) => ({
      ...roles.find((r) => r.slug === slug)!,
      permissions: [users],
    }));
    api.setRolePermissions.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error("editor is locked"));

    renderPage();
    fireEvent.click(await screen.findByLabelText("admin: users:read"));
    fireEvent.click(screen.getByLabelText("editor: users:read"));
    await waitFor(() => expect(api.getRoleWithPermissions).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Save" }));

    expect(await screen.findByText("editor is locked")).toBeTruthy();
    await waitFor(() => expect(api.getRoleWithPermissions.mock.calls.length).toBeGreaterThan(2));
  });

  const asSuperAdminWith = (...roles: Array<ReturnType<typeof role>>) => {
    auth.role = "super_admin";
    api.getRoles.mockResolvedValue(roles);
    api.getPermissions.mockResolvedValue([permission("users:read", "users")]);
    api.getRoleWithPermissions.mockImplementation(async (slug: string) => ({
      ...roles.find((r) => r.slug === slug)!,
      permissions: [],
    }));
  };

  it("creates a role, building the identifier from a Vietnamese name", async () => {
    asSuperAdminWith(role("admin", 1));
    api.createRole.mockResolvedValue({});
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "New role" }));
    const dialog = within(await screen.findByRole("dialog"));
    const submit = dialog.getByRole("button", { name: "Create role" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.change(dialog.getByLabelText("Name"), { target: { value: "Biên tập viên Đề thi" } });
    expect((dialog.getByLabelText("Identifier") as HTMLInputElement).value).toBe("bien_tap_vien_de_thi");
    fireEvent.click(submit);

    await waitFor(() =>
      expect(api.createRole).toHaveBeenCalledWith({
        name: "Biên tập viên Đề thi", slug: "bien_tap_vien_de_thi", description: undefined,
      }),
    );
    expect(await screen.findByText(/Role Biên tập viên Đề thi created/)).toBeTruthy();
  });

  it("deletes only custom roles, after a confirmation, and shows why one is refused", async () => {
    asSuperAdminWith(role("admin", 1), { ...role("editor", 1), is_system: false });
    api.deleteRole.mockRejectedValue(new Error("2 user(s) still have this role."));
    renderPage();

    const button = await screen.findByRole("button", { name: "Delete role editor" });
    expect(screen.queryByRole("button", { name: "Delete role admin" })).toBeNull();
    fireEvent.click(button);
    expect(api.deleteRole).not.toHaveBeenCalled();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete role" }));

    await waitFor(() => expect(api.deleteRole).toHaveBeenCalledWith("editor"));
    expect((await screen.findByRole("alert")).textContent).toContain("still have this role");
  });

  it("offers a plain admin neither creating nor deleting", async () => {
    asSuperAdminWith({ ...role("editor", 1), is_system: false });
    auth.role = "admin";
    renderPage();

    await screen.findByText("users:read");
    expect(screen.queryByRole("button", { name: "New role" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete role editor" })).toBeNull();
  });
});
