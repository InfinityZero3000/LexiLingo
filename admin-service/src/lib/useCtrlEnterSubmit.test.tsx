// @vitest-environment jsdom
import { fireEvent, render, screen, cleanup } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useCtrlEnterSubmit } from "./useCtrlEnterSubmit";

afterEach(cleanup);

const Form = ({ onSubmit }: { onSubmit: () => void }) => {
  useCtrlEnterSubmit();
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit(); }}>
      <textarea aria-label="note" />
      <input aria-label="line" />
    </form>
  );
};

it("submits on Ctrl+Enter in a textarea only", () => {
  const onSubmit = vi.fn();
  render(<Form onSubmit={onSubmit} />);
  fireEvent.keyDown(screen.getByLabelText("note"), { key: "Enter" });
  fireEvent.keyDown(screen.getByLabelText("line"), { key: "Enter", ctrlKey: true });
  expect(onSubmit).not.toHaveBeenCalled();
  fireEvent.keyDown(screen.getByLabelText("note"), { key: "Enter", metaKey: true });
  expect(onSubmit).toHaveBeenCalledOnce();
});
