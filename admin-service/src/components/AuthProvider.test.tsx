// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider, useAuth } from "./AuthProvider";

const api = vi.hoisted(() => ({
  getCurrentUser: vi.fn(),
  googleLoginRequest: vi.fn(),
  logoutRequest: vi.fn(),
}));
vi.mock("../lib/authApi", () => api);

const profile = (id: string) => ({ id, email: `${id}@x.co`, username: id, role: "admin", is_admin: true, admin_access: true });

beforeEach(() => {
  const store = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  api.getCurrentUser.mockResolvedValue(profile("b"));
  api.googleLoginRequest.mockResolvedValue({ access_token: "a", refresh_token: "r" });
  api.logoutRequest.mockResolvedValue(undefined);
});
afterEach(cleanup);

const mount = () => {
  const client = new QueryClient();
  let auth!: ReturnType<typeof useAuth>;
  const Probe = () => {
    auth = useAuth();
    return null;
  };
  render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <Probe />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { client, auth: () => auth };
};

describe("AuthProvider cache hygiene", () => {
  it("empties the query cache on sign-out so the next admin never sees it", async () => {
    const { client, auth } = mount();
    client.setQueryData(["my-permissions"], { all: true, permissions: [] });
    act(() => auth().signOut());
    expect(client.getQueryData(["my-permissions"])).toBeUndefined();
  });

  it("empties the query cache before a different admin signs in", async () => {
    const { client, auth } = mount();
    client.setQueryData(["my-permissions"], { all: true, permissions: [] });
    await act(async () => {
      await auth().signInWithGoogle("google-id-token");
    });
    expect(client.getQueryData(["my-permissions"])).toBeUndefined();
  });
});
