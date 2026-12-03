// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { I18nProvider } from "../lib/i18n";
import { ImageUrlField, type ImageUploader } from "./ImageUrlField";

beforeEach(() => {
  const store = new Map<string, string>([["lexi_admin_locale", "en"]]);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
});
afterEach(cleanup);

const Harness = ({ upload, initial = "" }: { upload: ImageUploader; initial?: string }) => {
  const [value, setValue] = useState(initial);
  return (
    <I18nProvider>
      <ImageUrlField label="Thumbnail" value={value} onChange={setValue} upload={upload} />
    </I18nProvider>
  );
};

const png = (size = 10) => new File([new Uint8Array(size)], "pic.png", { type: "image/png" });
const pick = (file: File) => fireEvent.change(screen.getByTestId("image-field-file"), { target: { files: [file] } });
const urlBox = () => screen.getByLabelText("Thumbnail") as HTMLInputElement;

describe("ImageUrlField", () => {
  it("fills the URL from an uploaded file", async () => {
    const upload = vi.fn().mockResolvedValue("https://api.test/media/courses/a.png");
    render(<Harness upload={upload} />);
    pick(png());
    await waitFor(() => expect(urlBox().value).toBe("https://api.test/media/courses/a.png"));
    expect(upload).toHaveBeenCalledTimes(1);
  });

  it("still takes a typed URL", () => {
    render(<Harness upload={vi.fn()} />);
    fireEvent.change(urlBox(), { target: { value: "https://cdn.test/x.webp" } });
    expect(urlBox().value).toBe("https://cdn.test/x.webp");
  });

  it("refuses a file type or size the backend would refuse, without uploading", () => {
    const upload = vi.fn();
    render(<Harness upload={upload} />);
    pick(new File(["<svg/>"], "x.svg", { type: "image/svg+xml" }));
    expect(screen.getByRole("alert").textContent).toMatch(/PNG, JPG or WEBP/);
    pick(png(2 * 1024 * 1024 + 1));
    expect(screen.getByRole("alert").textContent).toMatch(/2 MB/);
    expect(upload).not.toHaveBeenCalled();
  });

  it("shows the upload error", async () => {
    render(<Harness upload={vi.fn().mockRejectedValue(new Error("Permission required: courses:create"))} />);
    pick(png());
    expect((await screen.findByRole("alert")).textContent).toBe("Permission required: courses:create");
  });

  it("does not let a slow upload overwrite a URL typed meanwhile", async () => {
    let resolve!: (url: string) => void;
    const upload = vi.fn(() => new Promise<string>((r) => (resolve = r)));
    render(<Harness upload={upload} />);
    pick(png());
    expect(screen.getByRole("button", { name: /Uploading/ })).toBeTruthy();
    fireEvent.change(urlBox(), { target: { value: "https://typed.test/y.png" } });
    await act(async () => resolve("https://api.test/media/courses/late.png"));
    expect(urlBox().value).toBe("https://typed.test/y.png");
  });

  it("clears the image", () => {
    render(<Harness upload={vi.fn()} initial="https://cdn.test/x.png" />);
    fireEvent.click(screen.getByRole("button", { name: "Remove image" }));
    expect(urlBox().value).toBe("");
  });
});
