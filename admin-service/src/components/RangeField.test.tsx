// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(cleanup);
import { RangeField } from "./RangeField";

const Harness = ({ max = 1_000_000 }: { max?: number }) => {
  const [v, setV] = useState(100);
  return <RangeField label="Gems" value={v} min={1} max={max} onChange={setV} presets={[1000, 5_000_000]} />;
};

describe("RangeField", () => {
  it("moves the number when the slider moves, ending at the max", () => {
    render(<Harness />);
    fireEvent.change(screen.getByRole("slider"), { target: { value: "1000" } });
    expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe("1000000");
  });

  it("moves the slider when a number is typed, and clamps to the max", () => {
    render(<Harness max={5000} />);
    const box = screen.getByRole("textbox") as HTMLInputElement;
    fireEvent.change(box, { target: { value: "99999" } });
    fireEvent.blur(box);
    expect(box.value).toBe("5000");
    expect((screen.getByRole("slider") as HTMLInputElement).value).toBe("1000");
  });

  it("offers presets only inside the allowed range", () => {
    render(<Harness max={50_000} />);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["1k", "50k"]);
  });
});
