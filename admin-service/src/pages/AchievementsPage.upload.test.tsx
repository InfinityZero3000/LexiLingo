// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { AchievementsPage, badgeImgUrl } from "./AchievementsPage";

const api = vi.hoisted(() => ({ listAchievements: vi.fn(), createAchievement: vi.fn(), updateAchievement: vi.fn(), deleteAchievement: vi.fn(), uploadBadgeImage: vi.fn() }));
vi.mock("../lib/adminApi", () => api);
vi.mock("../lib/env", () => ({ ENV: { backendUrl: "https://api.example/api/v1" } }));

const existing = { id: "existing-id", slug: "first_steps", name: "Custom First Steps", description: "Keep this description", condition_type: "lesson_complete", condition_value: 3, category: "lessons", rarity: "rare", badge_icon: "/media/badges/old.png", badge_color: "#137FEC", xp_reward: 27, gems_reward: 8, is_hidden: false };
const image = (name: string) => new File(["image-data"], name, { type: "image/png" });
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(r => { resolve = r; }); return { promise, resolve }; }
function upload(file: File) { fireEvent.change(screen.getByLabelText("Choose badge image"), { target: { files: [file] } }); }
async function openCreate() {
  render(<I18nProvider><ConfirmProvider><AchievementsPage /></ConfirmProvider></I18nProvider>);
  await waitFor(() => expect(api.listAchievements).toHaveBeenCalled());
  fireEvent.click(screen.getByRole("button", { name: "+ Add Achievement" }));
  return within(screen.getByRole("dialog"));
}

describe("achievement image upload", () => {
  it("resolves only bundled artwork for a slug without an uploaded icon", () => {
    expect(badgeImgUrl({ slug: "first_steps" })).toContain("/common-lesson.png");
    expect(badgeImgUrl({ slug: "pronunciation_master" })).toContain("/pronunciation-pro.png");
    expect(badgeImgUrl({ slug: "xp_champion" })).toBeNull();
    expect(badgeImgUrl({ slug: "constructor" })).toBeNull();
  });

  beforeEach(() => {
    vi.stubGlobal("localStorage", { getItem: () => null, setItem: vi.fn() });
    vi.stubGlobal("IntersectionObserver", class {
      constructor(private callback: (entries: { isIntersecting: boolean }[]) => void) {}
      observe() { this.callback([{ isIntersecting: true }]); }
      disconnect() {}
      unobserve() {}
    });
    api.listAchievements.mockResolvedValue({ data: [] });
    api.uploadBadgeImage.mockResolvedValue({ data: { url: "/media/badges/new.png", filename: "uuid.png" } });
    api.createAchievement.mockResolvedValue({});
    api.updateAchievement.mockResolvedValue({});
  });
  afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

  it("creates an upload-only game badge using the original filename, not the storage UUID", async () => {
    const dialog = await openCreate();
    upload(image("game-champion.png"));
    await waitFor(() => expect((dialog.getByLabelText("Name *") as HTMLInputElement).value).toBe("Game Champion"));
    expect((dialog.getByLabelText("Category") as HTMLSelectElement).value).toBe("games");
    expect((dialog.getByLabelText("Condition *") as HTMLSelectElement).value).toBe("game_complete");
    expect((dialog.getByLabelText("Value") as HTMLInputElement).value).toBe("100");
    fireEvent.submit(dialog.getByLabelText("Name *").closest("form")!);
    await waitFor(() => expect(api.createAchievement).toHaveBeenCalledWith(expect.objectContaining({ name: "Game Champion", slug: "game_champion", badge_icon: "/media/badges/new.png", condition_type: "game_complete", condition_value: 100, category: "games" })));
  });

  it("omits a blank slug when saving a manually named achievement", async () => {
    const dialog = await openCreate();
    fireEvent.change(dialog.getByLabelText("Name *"), { target: { value: "Custom Badge" } });
    fireEvent.change(dialog.getByLabelText("Description *"), { target: { value: "Custom unlock target" } });
    fireEvent.submit(dialog.getByLabelText("Name *").closest("form")!);
    await waitFor(() => expect(api.createAchievement).toHaveBeenCalled());
    expect(api.createAchievement.mock.calls[0][0].slug).toBeUndefined();
  });

  it("preserves manually edited fields while a pending upload fills untouched metadata", async () => {
    const pending = deferred<{ data: { url: string } }>();
    api.uploadBadgeImage.mockReturnValue(pending.promise);
    const dialog = await openCreate();
    upload(image("game-champion.png"));
    fireEvent.change(dialog.getByLabelText("Name *"), { target: { value: "My Champion" } });
    await act(async () => pending.resolve({ data: { url: "/media/badges/new.png" } }));
    await waitFor(() => expect((dialog.getByLabelText("Condition *") as HTMLSelectElement).value).toBe("game_complete"));
    expect((dialog.getByLabelText("Name *") as HTMLInputElement).value).toBe("My Champion");
    expect((dialog.getByLabelText("Category") as HTMLSelectElement).value).toBe("games");
  });

  it("preserves existing metadata when replacing artwork, until suggestions are explicitly applied", async () => {
    api.listAchievements.mockResolvedValue({ data: [existing] });
    render(<I18nProvider><ConfirmProvider><AchievementsPage /></ConfirmProvider></I18nProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    upload(image("game-champion.png"));
    const dialog = within(screen.getByRole("dialog"));
    await dialog.findByText(/Suggestions from filename: Game Champion/);
    expect((dialog.getByLabelText("Name *") as HTMLInputElement).value).toBe(existing.name);
    expect((dialog.getByLabelText("Value") as HTMLInputElement).value).toBe("3");
    fireEvent.click(dialog.getByRole("button", { name: "Apply filename suggestions" }));
    expect((dialog.getByLabelText("Name *") as HTMLInputElement).value).toBe("Game Champion");
    expect((dialog.getByLabelText("Value") as HTMLInputElement).value).toBe("100");
  });

  it("replaces an existing matching achievement instead of creating a duplicate", async () => {
    api.listAchievements.mockResolvedValue({ data: [existing] });
    const dialog = await openCreate();
    upload(image("common-lesson.png"));
    fireEvent.click(await dialog.findByRole("button", { name: "Use image for existing achievement: Custom First Steps" }));
    expect((dialog.getByLabelText("Name *") as HTMLInputElement).value).toBe(existing.name);
    fireEvent.submit(dialog.getByLabelText("Name *").closest("form")!);
    await waitFor(() => expect(api.updateAchievement).toHaveBeenCalledWith(existing.id, expect.objectContaining({ name: existing.name, description: existing.description, condition_value: 3, xp_reward: 27, gems_reward: 8, badge_icon: "/media/badges/new.png" })));
    expect(api.createAchievement).not.toHaveBeenCalled();
  });

  it("shows replacement artwork even if the old table image exhausted its retries", async () => {
    api.listAchievements.mockResolvedValueOnce({ data: [existing] })
      .mockResolvedValue({ data: [{ ...existing, badge_icon: "/media/badges/new.png" }] });
    render(<I18nProvider><ConfirmProvider><AchievementsPage /></ConfirmProvider></I18nProvider>);
    await screen.findByText(existing.name);
    await waitFor(() => expect(document.querySelector<HTMLImageElement>("tbody img")?.src).toBe("https://api.example/media/badges/old.png"));
    vi.useFakeTimers();
    for (let attempt = 0; attempt < 3; attempt++) {
      const oldImage = document.querySelector<HTMLImageElement>("tbody img");
      expect(oldImage).not.toBeNull();
      await act(async () => {
        fireEvent.error(oldImage!);
        await vi.advanceTimersByTimeAsync(2000);
      });
    }
    expect(document.querySelector("tbody img")).toBeNull();
    vi.useRealTimers();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    upload(image("common-lesson.png"));
    const dialog = within(screen.getByRole("dialog"));
    await dialog.findByText(/Suggestions from filename/);
    fireEvent.submit(dialog.getByLabelText("Name *").closest("form")!);
    await waitFor(() => expect(document.querySelector<HTMLImageElement>("tbody img")?.src).toBe("https://api.example/media/badges/new.png"));
  });

  it("requires a reviewed unlock condition for a new unsupported badge", async () => {
    const dialog = await openCreate();
    upload(image("news-explorer.png"));
    await waitFor(() => expect((dialog.getByLabelText("Name *") as HTMLInputElement).value).toBe("News Explorer"));
    expect((dialog.getByLabelText("Condition *") as HTMLSelectElement).value).toBe("");
    expect((dialog.getByRole("button", { name: "Create" }) as HTMLButtonElement).disabled).toBe(true);
    expect((dialog.getByLabelText("Hidden until unlocked") as HTMLInputElement).checked).toBe(true);
  });

  it("blocks save during upload and ignores a late upload after cancel and reopen", async () => {
    const pending = deferred<{ data: { url: string } }>();
    api.uploadBadgeImage.mockReturnValue(pending.promise);
    const dialog = await openCreate();
    upload(image("game-champion.png"));
    expect((dialog.getByRole("button", { name: "Create" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.submit(dialog.getByLabelText("Name *").closest("form")!);
    expect(api.createAchievement).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "+ Add Achievement" }));
    await act(async () => pending.resolve({ data: { url: "/media/badges/late.png" } }));
    expect((screen.getByLabelText("Name *") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("Badge Icon URL") as HTMLInputElement).value).toBe("");
  });

  it("shows an upload failure inside the form and lets the user retry", async () => {
    api.uploadBadgeImage.mockRejectedValueOnce(new Error("Upload unavailable"));
    const dialog = await openCreate();
    upload(image("game-champion.png"));
    expect(await dialog.findByRole("alert")).toHaveProperty("textContent", "Upload unavailable");
    upload(image("game-champion.png"));
    await waitFor(() => expect((dialog.getByLabelText("Name *") as HTMLInputElement).value).toBe("Game Champion"));
    expect(dialog.queryByRole("alert")).toBeNull();
  });

  it("rejects an invalid file before making any upload request", async () => {
    const dialog = await openCreate();
    upload(new File(["<svg/>"], "badge.svg", { type: "image/svg+xml" }));
    expect(dialog.getByRole("alert").textContent).toContain("PNG, JPEG or WebP");
    expect(api.uploadBadgeImage).not.toHaveBeenCalled();
  });
});
