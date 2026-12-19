import { useEffect } from "react";

/** Ctrl/Cmd+Enter inside any textarea submits its form, so long notes never need a trip to the mouse. */
export const useCtrlEnterSubmit = () => {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Enter" || !(e.ctrlKey || e.metaKey) || e.isComposing || e.defaultPrevented) return;
      const el = e.target;
      if (!(el instanceof HTMLTextAreaElement) || !el.form) return;
      e.preventDefault();
      el.form.requestSubmit();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
};
