// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { I18nProvider } from "../lib/i18n";
import { ColorField, HEX_COLOR_PATTERN } from "./ColorField";

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
});
afterEach(cleanup);

const mount = (value: string, onChange = vi.fn()) => {
  render(
    <I18nProvider>
      <ColorField value={value} onChange={onChange} presets={["#16A34A", "#137FEC"]} fallback="#FF4D00" />
    </I18nProvider>,
  );
  return onChange;
};

describe("ColorField", () => {
  it("names each swatch and marks the chosen one", () => {
    mount("#16a34a");
    const group = screen.getByRole("group", { name: "Suggested colours" });
    expect(group).toBeTruthy();
    expect(screen.getByRole("button", { name: "#16A34A" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "#137FEC" }).getAttribute("aria-pressed")).toBe("false");
  });

  it("sends a preset when a swatch is picked", () => {
    const onChange = mount("");
    fireEvent.click(screen.getByRole("button", { name: "#137FEC" }));
    expect(onChange).toHaveBeenCalledWith("#137FEC");
  });

  it("asks the browser to refuse what the server would refuse", () => {
    const pattern = new RegExp(`^(?:${HEX_COLOR_PATTERN})$`);
    expect(["#16A34A", "#8016A34A"].every((v) => pattern.test(v))).toBe(true);
    expect(["red", "#FFF", "16A34A"].some((v) => pattern.test(v))).toBe(false);
  });
});
