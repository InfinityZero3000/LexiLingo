// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { ContentQaQueuePage } from "./ContentQaQueuePage";

const api = vi.hoisted(() => ({ listContentQaQueue: vi.fn(), getContentAgentPreview: vi.fn(), applyContentAgentJob: vi.fn() }));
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
  Object.values(api).forEach((fn) => fn.mockReset());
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

describe("ContentQaQueuePage review", () => {
  const job = (id: string) => ({
    id, status: "preview_ready", config: { title_focus: `Job ${id}` }, updated_at: "2026-12-01T00:00:00Z",
    created_entity_ids: {}, blocking_errors: [], warnings: [],
  });
  const preview = (id: string) => ({
    courses: [{ title: "C", units: [{ title: "U", lessons: [{ title: `Lesson of ${id}`, vocabulary: [], exercises: [] }] }] }],
    quality: { blocking_errors: [], warnings: [] }, source_manifest: [],
  });
  const apply = () => screen.getByRole("button", { name: /Apply/ }) as HTMLButtonElement;

  it("applies only the job whose preview is on screen", async () => {
    const answers: Record<string, (v: unknown) => void> = {};
    api.listContentQaQueue.mockResolvedValue({ reviewable: [job("a"), job("b")], failed: [], applied: [], total: 2 });
    api.getContentAgentPreview.mockImplementation((id: string) => new Promise((r) => { answers[id] = r; }));
    api.applyContentAgentJob.mockResolvedValue({});
    mount();
    fireEvent.click(await screen.findByRole("button", { name: /Job b/ }));
    await waitFor(() => expect(answers.b).toBeTruthy());

    await act(async () => { answers.a(preview("a")); });
    expect(screen.queryByText("Lesson of a")).toBeNull();
    expect(apply().disabled).toBe(true);

    await act(async () => { answers.b(preview("b")); });
    expect(screen.getByText("Lesson of b")).toBeTruthy();
    fireEvent.click(apply());
    await waitFor(() => expect(api.applyContentAgentJob).toHaveBeenCalledWith("b"));
  });

  it("offers a retry, not Apply, when the preview cannot be loaded", async () => {
    api.listContentQaQueue.mockResolvedValue({ reviewable: [job("a")], failed: [], applied: [], total: 1 });
    api.getContentAgentPreview.mockRejectedValueOnce(new Error("offline")).mockResolvedValue(preview("a"));
    mount();
    expect((await screen.findByRole("alert")).textContent).toContain("Could not load this preview");
    expect(apply().disabled).toBe(true);
    fireEvent.click(screen.getByRole("alert").querySelector("button")!);
    await screen.findByText("Lesson of a");
    expect(apply().disabled).toBe(false);
  });
});
