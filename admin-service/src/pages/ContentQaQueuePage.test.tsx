// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { ContentQaQueuePage } from "./ContentQaQueuePage";

const api = vi.hoisted(() => ({ listContentQaQueue: vi.fn() }));
vi.mock("../lib/contentAgentApi", async (orig) => ({ ...(await orig<object>()), ...api }));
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
  api.listContentQaQueue.mockReset();
  api.listContentQaQueue.mockResolvedValue({ reviewable: [], failed: [], applied: [], total: 0 });
});
afterEach(cleanup);

const mount = () =>
  render(
    <I18nProvider>
      <ConfirmProvider>
        <MemoryRouter>
          <ContentQaQueuePage />
        </MemoryRouter>
      </ConfirmProvider>
    </I18nProvider>,
  );

const launchers = () => [...document.querySelectorAll("button")].filter((b) => /generate with/i.test(b.textContent ?? ""));

describe("ContentQaQueuePage agent launchers", () => {
  it("are hidden without content_agent:create, so a read-only reviewer never meets a 403", async () => {
    perms.allowed = false;
    mount();
    await waitFor(() => expect(api.listContentQaQueue).toHaveBeenCalled());
    expect(launchers()).toHaveLength(0);
  });

  it("are shown in the header and the empty state with it", async () => {
    mount();
    await waitFor(() => expect(api.listContentQaQueue).toHaveBeenCalled());
    expect(launchers()).toHaveLength(2);
  });
});
