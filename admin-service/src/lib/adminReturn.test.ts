import { expect, it } from "vitest";
import { adminReturnPath } from "./adminReturn";

it("retains deep links only inside the permitted admin area", () => {
  expect(adminReturnPath("admin", "/admin/kg/prerequisites")).toBe("/admin/kg/prerequisites");
  expect(adminReturnPath("super_admin", "/admin/users")).toBe("/admin/users");
  expect(adminReturnPath("super_admin", "/super/db")).toBe("/super/db");
  expect(adminReturnPath("admin", "/super/db")).toBe("/admin");
  for (const path of [undefined, {}, "//host", "https://host", "/admin/../super", "/admin/%2F", "/admin/users?token=x", "/admin/users#x"]) {
    expect(adminReturnPath("super_admin", path)).toBe("/super");
  }
});
