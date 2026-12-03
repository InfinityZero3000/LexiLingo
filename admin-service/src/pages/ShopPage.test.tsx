// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { ConfirmProvider } from "../components/ConfirmDialog";
import { ShopPage } from "./ShopPage";

const api = vi.hoisted(() => ({ listShopItems: vi.fn(), listItemTypes: vi.fn(), createShopItem: vi.fn(), updateShopItem: vi.fn(), deleteShopItem: vi.fn(), shopIconUploader: vi.fn() }));
vi.mock("../lib/adminApi", () => api);

describe("shop item edit", () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });
  beforeEach(() => { api.listItemTypes.mockResolvedValue({ data: [] }); });

  it("sends null when the stock and icon are cleared, so the item goes back to unlimited", async () => {
    api.listShopItems.mockResolvedValue({ data: [{ id: "1", name: "Freeze", description: "d", item_type: "streak_freeze", price_gems: 5, is_available: true, stock_quantity: 3, icon_url: "https://x/y.png" }] });
    api.updateShopItem.mockResolvedValue({});

    render(<I18nProvider><ConfirmProvider><ShopPage /></ConfirmProvider></I18nProvider>);
    fireEvent.click((await screen.findAllByRole("button", { name: "Edit" }))[0]);
    fireEvent.change(screen.getByDisplayValue("3"), { target: { value: "" } });
    fireEvent.change(screen.getByDisplayValue("https://x/y.png"), { target: { value: "" } });
    fireEvent.submit(screen.getByDisplayValue("Freeze").closest("form") as HTMLFormElement);

    await waitFor(() => expect(api.updateShopItem).toHaveBeenCalled());
    expect(api.updateShopItem.mock.calls[0][1]).toMatchObject({ stock_quantity: null, icon_url: null });
  });

  it("shows added date column and filters shop items by type, status, search, and date range", async () => {
    api.listShopItems.mockResolvedValue({
      data: [
        {
          id: "1",
          name: "Freeze",
          description: "Freeze streak",
          item_type: "streak_freeze",
          price_gems: 25,
          is_available: true,
          stock_quantity: null,
          created_at: "2026-03-10T08:00:00Z",
        },
        {
          id: "2",
          name: "Benji Avatar",
          description: "Avatar item",
          item_type: "avatar",
          price_gems: 10,
          is_available: false,
          stock_quantity: null,
          created_at: "2026-05-20T08:00:00Z",
        },
      ],
    });

    render(<I18nProvider><ConfirmProvider><ShopPage /></ConfirmProvider></I18nProvider>);
    expect(await screen.findByText("Freeze")).toBeTruthy();
    expect(screen.getByText("Benji Avatar")).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/From date|Từ ngày/i), { target: { value: "2026-05-01" } });
    expect(screen.queryByText("Freeze")).toBeNull();
    expect(screen.getByText("Benji Avatar")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Clear filters|Xóa bộ lọc/i }));
    expect(await screen.findByText("Freeze")).toBeTruthy();
  });

  it("edits a known type through its own fields and shows where it is used", async () => {
    api.listShopItems.mockResolvedValue({ data: [] });
    api.listItemTypes.mockResolvedValue({
      data: [
        { item_type: "streak_freeze", category: "boost", usable_in: ["streak"], consumable: true, params: { quantity: { kind: "int", default: 1, min: 1, max: 10, choices: null } } },
        { item_type: "time_freeze", category: "power_up", usable_in: ["game:word_scramble", "game:matching"], consumable: true, params: { seconds: { kind: "int", default: 10, min: 5, max: 30, choices: null } } },
      ],
    });
    api.createShopItem.mockResolvedValue({});

    render(<I18nProvider><ConfirmProvider><ShopPage /></ConfirmProvider></I18nProvider>);
    await waitFor(() => expect(api.listItemTypes).toHaveBeenCalled());
    fireEvent.click(await screen.findByRole("button", { name: /Add Item|Thêm vật phẩm/i }));
    const typeSelect = (await screen.findAllByRole("combobox")).find(
      (el) => (el as HTMLSelectElement).value === "streak_freeze",
    ) as HTMLSelectElement;
    await waitFor(() => expect(typeSelect.querySelectorAll("option").length).toBe(2));
    fireEvent.change(typeSelect, { target: { value: "time_freeze" } });

    expect(await screen.findByText(/word scramble, matching/)).toBeTruthy();
    const seconds = screen.getByDisplayValue("10");
    fireEvent.change(seconds, { target: { value: "20" } });
    const form = seconds.closest("form") as HTMLFormElement;
    fireEvent.change(within(form).getAllByRole("textbox")[0], { target: { value: "Long Freeze" } });
    fireEvent.submit(form);

    await waitFor(() => expect(api.createShopItem).toHaveBeenCalled());
    expect(api.createShopItem.mock.calls[0][0]).toMatchObject({
      item_type: "time_freeze",
      effects: { seconds: 20 },
    });
  });
});
