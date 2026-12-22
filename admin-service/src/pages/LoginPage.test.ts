// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { NoAdminRoleError } from "../lib/api";
import en from "../lib/i18n/en";
import vi from "../lib/i18n/vi";
import { loginErrorMessage } from "./LoginPage";

describe("loginErrorMessage", () => {
  it("recognises a missing admin role by its type, in either language", () => {
    const err = new NoAdminRoleError("whatever the wording");
    expect(loginErrorMessage(err, en.login)).toBe(en.login.noPermission);
    expect(loginErrorMessage(err, vi.login)).toBe(vi.login.noPermission);
  });

  it("keeps the server's wording otherwise", () => {
    expect(loginErrorMessage(new Error("User is inactive"), en.login)).toBe(en.login.accountDisabled);
    expect(loginErrorMessage(new Error("Token expired"), en.login)).toBe("Token expired");
    expect(loginErrorMessage(undefined, en.login)).toBe(en.login.loginFailed);
  });
});
